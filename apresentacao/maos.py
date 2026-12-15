"""Interpretação das mãos.

  FiltroOneEuro / Filtro2D   suavização sem atraso perceptível
  Mao             medidas da mão (palma, pinça) e gesto reconhecido
  SeletorMao      trava o controle numa única pessoa
  POSE_*          poses de referência (tutorial e simulação)
  MaoSimulada     mão controlada pelo mouse, para testar sem webcam
"""


import math
from functools import cached_property

from ursina import held_keys, mouse


# ======================================================================
# FILTRO ONE EURO
# ======================================================================
#
# Filtro One Euro (Casiez, Roussel e Vogel, 2012).
#
# Suaviza muito quando o sinal está quase parado (elimina o tremor da
# mão) e quase nada quando ele se move rápido (sem atraso perceptível).
# A média móvel, ao contrário, atrasa sempre o mesmo tanto.
#
#   min_cutoff  menor = mais suave parado (mais "pesado")
#   beta        maior = responde mais rápido ao movimento

class FiltroOneEuro:

    def __init__(self, min_cutoff=1.0, beta=0.0, d_cutoff=1.0):

        self.min_cutoff = min_cutoff
        self.beta = beta
        self.d_cutoff = d_cutoff
        self.reiniciar()

    def reiniciar(self):

        self._x = None
        self._dx = 0.0
        self._t = None

    @staticmethod
    def _alpha(cutoff, dt):

        tau = 1.0 / (2.0 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def __call__(self, x, t):

        if self._t is None:
            self._x = x
            self._t = t
            return x

        dt = max(t - self._t, 1e-4)

        dx = (x - self._x) / dt
        a_d = self._alpha(self.d_cutoff, dt)
        self._dx = a_d * dx + (1.0 - a_d) * self._dx

        cutoff = self.min_cutoff + self.beta * abs(self._dx)
        a = self._alpha(cutoff, dt)

        self._x = a * x + (1.0 - a) * self._x
        self._t = t

        return self._x


class Filtro2D:
    """Dois filtros One Euro (x e y) com os mesmos parâmetros."""

    def __init__(self, **parametros):
        self.fx = FiltroOneEuro(**parametros)
        self.fy = FiltroOneEuro(**parametros)

    def reiniciar(self):
        self.fx.reiniciar()
        self.fy.reiniciar()

    def __call__(self, ponto, t):
        return self.fx(ponto[0], t), self.fy(ponto[1], t)


# ======================================================================
# GEOMETRIA DA MÃO E TRAVA EM UMA PESSOA
# ======================================================================
#
# Geometria da mão e escolha da mão que controla a apresentação.
#
# Os 21 pontos (landmarks) do MediaPipe chegam normalizados na imagem
# (x e y entre 0 e 1, com y para baixo):
#
#    0 pulso            4 ponta do polegar
#    5  9 13 17  base dos dedos (MCP)
#    6 10 14 18  articulação do meio (PIP)
#    8 12 16 20  pontas dos dedos
#
# Todas as medidas são divididas pelo tamanho da palma, então não
# dependem da distância entre a pessoa e a câmera.

PULSO = 0
POLEGAR_PONTA = 4
INDICADOR_BASE = 5
INDICADOR_PIP = 6
INDICADOR_PONTA = 8
MEDIO_BASE = 9

PONTOS_PALMA = (0, 5, 9, 13, 17)

# (ponta, articulação do meio) de médio, anelar e mínimo
OUTROS_DEDOS = ((12, 10), (16, 14), (20, 18))

CONEXOES = (
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (17, 18), (18, 19), (19, 20),
    (0, 17),
)

# Gestos reconhecidos
ABERTA = "aberta"
PUNHO = "punho"
APONTANDO = "apontando"


class Mao:

    def __init__(self, pontos, punho_fator=1.0):
        self.pontos = pontos
        self.punho_fator = punho_fator

    @cached_property
    def palma(self) -> float:
        """Tamanho da palma (pulso -> base do dedo médio)."""
        return max(math.dist(self.pontos[PULSO], self.pontos[MEDIO_BASE]), 1e-4)

    @cached_property
    def centro(self):
        """Centro da palma: não se move quando os dedos fazem pinça."""
        xs = [self.pontos[i][0] for i in PONTOS_PALMA]
        ys = [self.pontos[i][1] for i in PONTOS_PALMA]
        return sum(xs) / len(xs), sum(ys) / len(ys)

    @property
    def ponta_indicador(self):
        return self.pontos[INDICADOR_PONTA]

    @cached_property
    def pinca(self) -> float:
        """Distância polegar-indicador dividida pela palma
        (~0.1 dedos juntos, ~1.0 abertos)."""
        return math.dist(
            self.pontos[POLEGAR_PONTA], self.pontos[INDICADOR_PONTA]
        ) / self.palma

    def _dobrado(self, ponta, pip):
        # Dedo dobrado: a ponta fica mais perto do pulso do que a
        # articulação do meio.
        pulso = self.pontos[PULSO]
        return (
            math.dist(self.pontos[ponta], pulso)
            < math.dist(self.pontos[pip], pulso) * self.punho_fator
        )

    def _esticado(self, ponta, pip):
        pulso = self.pontos[PULSO]
        return (
            math.dist(self.pontos[ponta], pulso)
            > math.dist(self.pontos[pip], pulso) * 1.05
        )

    @cached_property
    def gesto(self) -> str:

        outros_dobrados = all(self._dobrado(p, m) for p, m in OUTROS_DEDOS)

        if outros_dobrados and self._dobrado(INDICADOR_PONTA, INDICADOR_PIP):
            return PUNHO

        if outros_dobrados and self._esticado(INDICADOR_PONTA, INDICADOR_PIP):
            return APONTANDO

        return ABERTA


class SeletorMao:
    """Trava o controle em uma única pessoa.

    Sem mão travada: escolhe a mais próxima da câmera (maior palma)
    e mais central. Com mão travada: segue a mão mais próxima da
    posição anterior. Quem passa atrás (mão pequena) ou ao lado não
    rouba o controle. A trava só é liberada depois de
    `tempo_perda_trava` segundos sem ver a mão.
    """

    def __init__(self, cfg: dict):

        self.cfg = cfg
        self.centro_travado = None
        self.ultimo_visto = 0.0

    @property
    def travada(self) -> bool:
        return self.centro_travado is not None

    def liberar(self):
        self.centro_travado = None

    def _pontuacao(self, mao: Mao) -> float:

        distancia_centro = math.dist(mao.centro, (0.5, 0.5))

        return (
            self.cfg["peso_tamanho"] * (mao.palma / 0.15)
            + self.cfg["peso_centralidade"] * (1.0 - distancia_centro / 0.7)
        )

    def selecionar(self, maos, agora):

        validas = [
            m for m in maos
            if m.palma >= self.cfg["tamanho_minimo_palma"]
        ]

        if self.travada:

            if validas:

                mais_proxima = min(
                    validas,
                    key=lambda m: math.dist(m.centro, self.centro_travado)
                )

                distancia = math.dist(mais_proxima.centro, self.centro_travado)

                if distancia <= self.cfg["distancia_max_reencontro"]:
                    self.centro_travado = mais_proxima.centro
                    self.ultimo_visto = agora
                    return mais_proxima

            if agora - self.ultimo_visto > self.cfg["tempo_perda_trava"]:
                self.liberar()

            return None

        if not validas:
            return None

        escolhida = max(validas, key=self._pontuacao)

        self.centro_travado = escolhida.centro
        self.ultimo_visto = agora

        return escolhida


# ======================================================================
# POSES DE REFERÊNCIA DA MÃO
# ======================================================================
#
# Poses de referência da mão (usadas pelo tutorial e pela simulação).

# Poses de referência: mão direita, palma para a câmera, y para cima.
# Unidades: altura da mão ~1.3.
POSE_ABERTA = [
    (0.00, 0.00),
    (-0.25, 0.15), (-0.42, 0.32), (-0.55, 0.48), (-0.65, 0.62),
    (-0.20, 0.62), (-0.24, 0.88), (-0.26, 1.04), (-0.28, 1.18),
    (0.00, 0.65), (0.00, 0.95), (0.00, 1.13), (0.00, 1.28),
    (0.18, 0.60), (0.21, 0.86), (0.23, 1.02), (0.25, 1.15),
    (0.33, 0.52), (0.40, 0.72), (0.44, 0.84), (0.47, 0.95),
]

POSE_PUNHO = [
    (0.00, 0.00),
    (-0.25, 0.15), (-0.35, 0.30), (-0.25, 0.45), (-0.10, 0.50),
    (-0.20, 0.62), (-0.22, 0.78), (-0.20, 0.62), (-0.18, 0.55),
    (0.00, 0.65), (0.00, 0.80), (0.00, 0.64), (0.00, 0.56),
    (0.18, 0.60), (0.18, 0.76), (0.18, 0.60), (0.17, 0.53),
    (0.33, 0.52), (0.34, 0.66), (0.33, 0.55), (0.31, 0.48),
]

POSE_PINCA = list(POSE_ABERTA)
POSE_PINCA[3], POSE_PINCA[4] = (-0.50, 0.60), (-0.44, 0.80)
POSE_PINCA[6], POSE_PINCA[7], POSE_PINCA[8] = (-0.26, 0.85), (-0.33, 0.92), (-0.42, 0.84)

POSE_APONTANDO = list(POSE_PUNHO)
POSE_APONTANDO[6], POSE_APONTANDO[7], POSE_APONTANDO[8] = (-0.24, 0.88), (-0.26, 1.04), (-0.28, 1.18)


def misturar_poses(a, b, t):
    return [(xa + (xb - xa) * t, ya + (yb - ya) * t) for (xa, ya), (xb, yb) in zip(a, b)]


# ======================================================================
# MÃO SIMULADA COM O MOUSE
# ======================================================================
#
# Mão simulada com o mouse, para testar sem webcam.
#
# Ative com "simular_mao_com_mouse": true (config.json) ou
# `python main.py --simular-mao`.
#
#   mover o mouse          mão aberta (girar)
#   botão direito          pinça (segurar aproxima o zoom, soltar afasta)
#   barra de espaço        apontar (a ponta do indicador fica no mouse)
#   botão esquerdo         punho (próximo produto)

class MaoSimulada:

    TAMANHO = 0.16   # altura da mão em fração da imagem

    def __init__(self):
        self._pinca = 0.0

    def gerar(self, fundo, dt):

        if mouse.position is None:
            return []

        cx, cy = fundo.tela_para_imagem((mouse.position.x, mouse.position.y))

        if held_keys["left mouse"]:
            pose = POSE_PUNHO
        elif held_keys["space"]:
            pose = POSE_APONTANDO
            # Desloca para que a ponta do indicador fique no mouse.
            tx, ty = pose[8]
            cx, cy = cx - tx * self.TAMANHO, cy + (ty - 0.6) * self.TAMANHO
        else:
            alvo = 1.0 if held_keys["right mouse"] else 0.0
            self._pinca += (alvo - self._pinca) * min(dt * 8, 1.0)
            pose = misturar_poses(POSE_ABERTA, POSE_PINCA, self._pinca)

        s = self.TAMANHO
        # Pose: y para cima; imagem: y para baixo.
        return [[(cx + x * s, cy - (y - 0.6) * s) for x, y in pose]]
