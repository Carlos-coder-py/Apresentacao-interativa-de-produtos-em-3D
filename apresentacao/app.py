"""Controlador da apresentação: junta câmera, gestos, produtos e
interface, e decide o modo atual.

Modos:
  INTERATIVO  há um visitante com a mão travada controlando
  ESPERA      ninguém interagindo: rotação automática e, depois de
              alguns segundos, o tutorial animado
  ATRATOR     muito tempo sem ninguém: tour automático pelos hotspots,
              troca de produto e alternância de idiomas, para atrair
              quem passa. Qualquer mão levantada volta ao INTERATIVO.

Teclas (operador):
  F3 debug   F4 ou M marcar hotspot   L idioma   ← → produto
  F11 tela cheia (Esc sai da tela cheia)   Ctrl+Shift+Q sair
"""


import math
import time as relogio
from pathlib import Path

from ursina import (
    application,
    camera,
    color,
    destroy,
    Entity,
    held_keys,
    lerp,
    Text,
    Vec2,
    time,
    window,
)

from .camera import CapturaMaos, FundoWebcam
from .config import Idiomas, obter_log
from .hotspots import GerenciadorHotspots
from .interface import (
    BarraPunho,
    configurar_fonte,
    EsqueletoMao,
    Logo,
    PainelProduto,
    PainelQRCode,
    PontosNavegacao,
    rgb,
    TutorialAnimado,
)
from .maos import (
    ABERTA,
    APONTANDO,
    Filtro2D,
    FiltroOneEuro,
    Mao,
    MaoSimulada,
    PUNHO,
    SeletorMao,
)
from .operacao import PainelDebug
from .produtos import (
    angulo_mais_proximo,
    criar_produto,
    criar_shader_pbr,
    validar_catalogo,
)


INTERATIVO = "interativo"
ESPERA = "espera"
ATRATOR = "atrator"


class Apresentacao(Entity):

    def __init__(self, cfg, script_principal: Path, simular_mao=False):

        # Fica False até o fim da inicialização: se algo falhar no meio,
        # o Ursina não chama update()/input() num objeto incompleto.
        self._pronto = False

        super().__init__()

        self.cfg = cfg
        self.log = obter_log()
        self.script_principal = script_principal

        self.idiomas = Idiomas(cfg.textos, cfg["idiomas"], cfg["idioma_padrao"])

        # O Ursina só ajusta a escala da interface no primeiro quadro do
        # loop. Como a tela de carregamento aparece antes disso, o ajuste
        # é feito aqui; sem ele, os textos saem ~20x maiores.
        window.update_aspect_ratio()

        ci = cfg["interface"]
        configurar_fonte(cfg.caminho(ci["fonte"]))

        # --- cena ------------------------------------------------------
        self.fundo = FundoWebcam(cfg["fundo"]["cor_sem_camera"])
        # Dois níveis: "inclinacao" inclina para cima/baixo e "pivot" gira
        # para os lados. Assim a inclinação é sempre relativa à tela (mão
        # para cima = frente do produto para cima), para qualquer lado que o
        # produto esteja virado. Com um nível só, ela invertia quando o
        # produto estava de costas para a posição inicial.
        self.inclinacao = Entity()
        self.pivot = Entity(parent=self.inclinacao)

        cena = cfg["cena"]
        camera.position = (0, 0, cena["camera_z"])
        camera.look_at(self.pivot)
        self.zoom_alvo = cena["camera_z"]

        # --- produtos (pré-carregados) ----------------------------------
        self.hotspots = GerenciadorHotspots(self.idiomas, ci, cfg["gestos"])
        self.produtos = self._carregar_produtos()
        self.idx = 0

        # --- interface ---------------------------------------------------
        self.logo = Logo(cfg.caminho(ci["logo"]), ci)
        self.painel = PainelProduto(self.idiomas, ci)
        self.qrcode = PainelQRCode(self.idiomas, ci)
        self.pontos = PontosNavegacao(len(self.produtos), ci["cor_destaque"])
        self.barra = BarraPunho(self.idiomas, ci)
        self.tutorial = TutorialAnimado(self.idiomas, ci)
        self.esqueleto = (
            EsqueletoMao(cor=color.white, opacidade=0.6, espessura=3, tamanho_ponto=9)
            if ci.get("mostrar_esqueleto", True) else None
        )
        self.debug = PainelDebug(cfg["deteccao"]["max_maos"], cena["tamanho_padrao"])

        self.idiomas.ao_mudar(self._atualizar_textos)

        # --- gestos ----------------------------------------------------
        self.seletor = SeletorMao(cfg["trava_mao"])
        f = cfg["filtro"]
        self.filtro_palma = Filtro2D(**f)
        self.filtro_cursor = Filtro2D(**f)
        self.filtro_pinca = FiltroOneEuro(**f)

        self.mao = None
        self.maos = []
        self.gesto = None
        self.cursor_tela = None
        self._palma_anterior = None
        self._pinca_anterior = None
        self._punho_inicio = None
        self._cooldown = 0.0

        self.rot_y_alvo = 0.0
        self.rot_x_alvo = 0.0
        self.modo = ESPERA
        self.ultimo_tempo_mao = relogio.time()
        self.transicao = None
        self._atrator = None
        self._ultimo_frame = -1

        self.simulador = MaoSimulada() if simular_mao else None

        self._ativar_produto(0)
        self._layout()

        # Aplica a tela cheia pelo mesmo caminho do F11 (o parâmetro do
        # Ursina na criação da janela nem sempre é respeitado).
        self.tela_cheia = False
        if cfg["quiosque"]["ativo"] or cfg["janela"].get("tela_cheia", False):
            self.definir_tela_cheia(True)

        # --- câmera e detecção (thread) -----------------------------------
        self.captura = CapturaMaos(
            cfg["camera"], cfg["fundo"], cfg["deteccao"],
            cfg.caminho(cfg["deteccao"]["modelo_tasks"]),
        )
        if self.simulador is None:
            self.captura.iniciar()
        else:
            self.log.info("Simulação de mão com o mouse ativa (sem webcam).")

        self._pronto = True

    # ==================================================================
    # CARREGAMENTO
    # ==================================================================

    def _carregar_produtos(self):

        validos = validar_catalogo(self.cfg.produtos, self.cfg.base_dir)
        if not validos:
            raise RuntimeError("Nenhum produto válido no catálogo (veja o log).")

        aviso = Text(parent=camera.ui, text="", origin=(0, 0), scale=1.2, color=color.white)
        shader = criar_shader_pbr()
        enviar_gpu = self.cfg["cena"].get("enviar_para_gpu_no_inicio", True)
        produtos = []

        for i, dados in enumerate(validos):

            nome = self.idiomas.escolher(dados.get("nome"), dados["id"])
            cabecalho = f"{self.idiomas.t('carregando')}  {i + 1}/{len(validos)}\n\n{nome}"
            aviso.text = cabecalho
            for _ in range(2):
                application.base.graphicsEngine.renderFrame()

            ultimo_quadro = [0.0]

            def aguardar(segundos, cabecalho=cabecalho):
                # Chamado enquanto o modelo é preparado em outro processo:
                # redesenhar a tela mantém a janela respondendo.
                if segundos - ultimo_quadro[0] >= 0.1:
                    ultimo_quadro[0] = segundos
                    aviso.text = (f"{cabecalho}\n\n{self.idiomas.t('preparando_modelo')}"
                                  f"  {int(segundos)} s")
                    application.base.graphicsEngine.renderFrame()

            try:
                produto = criar_produto(dados, self.pivot, shader, self.cfg["cena"],
                                        self.script_principal, aguardar)
            except Exception:
                self.log.exception("[IGNORADO] %s não carregou.", dados["id"])
                continue

            if produto is None:
                continue

            self.hotspots.criar_marcadores(produto, self.cfg["cena"]["tamanho_padrao"])

            if enviar_gpu:
                produto.entidade.prepareScene(application.base.win.getGsg())

            produto.mostrar(False)
            produtos.append(produto)
            self.log.info("Produto pronto: %s (%d hotspot(s)).", produto.id, len(produto.hotspots))

        destroy(aviso)

        if not produtos:
            raise RuntimeError("Nenhum produto pôde ser carregado (veja o log).")

        return produtos

    @property
    def produto(self):
        return self.produtos[self.idx]

    def _ativar_produto(self, indice):
        self.idx = indice
        for i, p in enumerate(self.produtos):
            p.mostrar(i == indice)
        self.produto.restaurar()
        self.hotspots.definir_produto(self.produto)
        self.pontos.selecionar(indice)
        self._atualizar_textos()

    def _atualizar_textos(self):
        self.painel.mostrar_produto(self.produto)
        self.qrcode.mostrar_produto(self.produto)
        self.tutorial.atualizar_textos()

    def _layout(self):
        self._aspecto = window.aspect_ratio
        self.logo.posicionar()
        self._atualizar_textos()
        self.fundo.ajustar_tamanho()

    # ==================================================================
    # TROCA DE PRODUTO
    # ==================================================================

    def trocar_produto(self, direcao=1):
        if self.transicao is not None or len(self.produtos) < 2:
            return
        self.hotspots.fechar()
        self.transicao = {
            "fase": 1,
            "t": 0.0,
            "destino": (self.idx + direcao) % len(self.produtos),
        }

    def _animar_transicao(self, dt):

        tr = self.transicao

        if tr["fase"] == 1:
            tr["t"] = min(tr["t"] + dt * 3.0, 1.0)
            self.produto.animar_saida(tr["t"])

            if tr["t"] >= 1.0:
                self.produto.mostrar(False)
                self.produto.restaurar()
                self._ativar_produto(tr["destino"])
                self.produto.animar_entrada(0.0)
                self.rot_x_alvo = 0.0
                tr["fase"], tr["t"] = 2, 0.0

        else:
            tr["t"] = min(tr["t"] + dt * 1.5, 1.0)
            self.produto.animar_entrada(tr["t"])

            if tr["t"] >= 1.0:
                self.produto.restaurar()
                self.transicao = None

    # ==================================================================
    # GESTOS
    # ==================================================================

    def _reiniciar_gestos(self):
        self._palma_anterior = None
        self._pinca_anterior = None
        self._punho_inicio = None
        self.cursor_tela = None
        self.filtro_palma.reiniciar()
        self.filtro_pinca.reiniciar()
        self.filtro_cursor.reiniciar()
        self.barra.esconder()

    def _processar_gestos(self, t):

        g = self.cfg["gestos"]
        mao = self.mao
        gesto = mao.gesto

        if gesto != self.gesto:
            self._reiniciar_gestos()
            self.gesto = gesto

        if gesto == PUNHO:
            if self._punho_inicio is None:
                self._punho_inicio = t
            progresso = (t - self._punho_inicio) / g["punho_tempo_confirma"]
            self.barra.mostrar(progresso)
            if progresso >= 1.0 and self._cooldown <= 0:
                self._cooldown = g["punho_cooldown"]
                self._punho_inicio = None
                self.barra.esconder()
                self.trocar_produto(1)
            return

        if gesto == APONTANDO:
            ponta = self.filtro_cursor(mao.ponta_indicador, t)
            self.cursor_tela = self.fundo.imagem_para_tela(ponta)
            return

        # Mão aberta: girar/inclinar pelo centro da palma, zoom pela pinça.
        palma = self.filtro_palma(mao.centro, t)

        if self._palma_anterior is not None:
            dx = palma[0] - self._palma_anterior[0]
            dy = palma[1] - self._palma_anterior[1]
            if abs(dx) > g["zona_morta_xy"]:
                self.rot_y_alvo -= dx * g["rotacao_y_sens"]
            if abs(dy) > g["zona_morta_xy"]:
                # dy < 0 = mão subindo (a imagem cresce para baixo) -> frente sobe.
                self.rot_x_alvo = min(max(self.rot_x_alvo - dy * g["rotacao_x_sens"],
                                          g["rotacao_x_min"]), g["rotacao_x_max"])
        self._palma_anterior = palma

        pinca = self.filtro_pinca(mao.pinca, t)
        if self._pinca_anterior is not None:
            dz = pinca - self._pinca_anterior
            if abs(dz) > g["zona_morta_zoom"]:
                cena = self.cfg["cena"]
                self.zoom_alvo = min(max(self.zoom_alvo - dz * g["zoom_sens"],
                                         cena["zoom_min"]), cena["zoom_max"])
        self._pinca_anterior = pinca

    # ==================================================================
    # MODOS
    # ==================================================================

    def _entrar_interativo(self):
        if self.modo == ATRATOR:
            self.hotspots.fechar()
            self.idiomas.definir(self.idiomas.padrao)
            self.log.info("Visitante detectado: saindo do modo atrator.")
        self.modo = INTERATIVO
        self._atrator = None

    def _entrar_atrator(self):
        self.modo = ATRATOR
        self._atrator = {"produto": None, "fila": [], "t_produto": 0.0, "t_hotspot": 0.0}
        self.zoom_alvo = self.cfg["cena"]["camera_z"]
        self.log.info("Modo atrator.")

    def _angulo_frontal(self, marcador):
        """Rotação do produto que deixa o hotspot de frente para a câmera."""
        original = self.pivot.rotation_y
        melhor, menor = 0, math.inf
        for angulo in range(0, 360, 5):
            self.pivot.rotation_y = angulo
            profundidade = marcador.get_position(camera).z
            if profundidade < menor:
                melhor, menor = angulo, profundidade
        self.pivot.rotation_y = original
        return melhor

    def _atualizar_atrator(self, dt):

        a = self._atrator
        cfg = self.cfg["atrator"]

        if self.transicao is not None:
            return

        if a["produto"] != self.idx:
            # Produto novo: monta o tour pelos hotspots.
            a.update(produto=self.idx, fila=list(self.produto.hotspots),
                     t_produto=0.0, t_hotspot=0.0)

        a["t_produto"] += dt

        if a["fila"]:
            marcador = a["fila"][0]
            if a["t_hotspot"] == 0.0:
                alvo = self._angulo_frontal(marcador)
                self.rot_y_alvo = angulo_mais_proximo(self.pivot.rotation_y, alvo)
                self.rot_x_alvo = 0.0
            a["t_hotspot"] += dt
            if a["t_hotspot"] > 1.3 and self.hotspots.aberto is not marcador:
                self.hotspots.abrir(marcador)
            if a["t_hotspot"] > cfg["tempo_por_hotspot"]:
                self.hotspots.fechar()
                a["fila"].pop(0)
                a["t_hotspot"] = 0.0
            return

        self.rot_y_alvo += self.cfg["cena"]["rotacao_automatica"] * dt
        self.rot_x_alvo = lerp(self.rot_x_alvo, 0, min(dt * 2, 1))

        if a["t_produto"] > cfg["tempo_por_produto"] and len(self.produtos) > 1:
            if cfg.get("alternar_idiomas", True):
                self.idiomas.proximo()
            self.trocar_produto(1)

    # ==================================================================
    # LOOP PRINCIPAL
    # ==================================================================

    def update(self):

        if not self._pronto:
            return

        dt = time.dt
        agora = relogio.time()
        tempos = self.cfg["tempos"]

        if abs(window.aspect_ratio - self._aspecto) > 0.001:
            self._layout()

        self._cooldown = max(self._cooldown - dt, 0.0)

        # --- câmera / mãos ------------------------------------------------
        res = self.captura.ler()
        frame_novo = res.frame_id != self._ultimo_frame
        self._ultimo_frame = res.frame_id

        if res.conectada and res.fundo is not None:
            if frame_novo:
                self.fundo.atualizar(res.fundo)
        else:
            self.fundo.esconder()

        pode_interagir = res.conectada or self.simulador is not None
        maos_brutas, instante = None, agora

        if self.simulador is not None:
            maos_brutas = self.simulador.gerar(self.fundo, dt)
        elif frame_novo and res.conectada:
            maos_brutas, instante = res.maos, res.instante
        elif not res.conectada:
            maos_brutas = []

        mao_nova = maos_brutas is not None
        if mao_nova:
            fator = self.cfg["gestos"]["punho_fator"]
            self.maos = [Mao(p, fator) for p in maos_brutas]
            self.mao = self.seletor.selecionar(self.maos, agora)

            if self.esqueleto is not None:
                if self.mao is not None:
                    self.esqueleto.atualizar([self.fundo.imagem_para_tela(p) for p in self.mao.pontos])
                else:
                    self.esqueleto.esconder()

        tem_mao = self.mao is not None

        if tem_mao:
            self.ultimo_tempo_mao = agora
            if self.modo != INTERATIVO:
                self._entrar_interativo()
        else:
            if self.gesto is not None:
                self._reiniciar_gestos()
                self.gesto = None
            sem_mao = agora - self.ultimo_tempo_mao
            if self.modo == INTERATIVO:
                self.modo = ESPERA
            if (self.modo == ESPERA and self.cfg["atrator"]["ativo"]
                    and not self.debug.marcando
                    and sem_mao > tempos["atrator_apos"]):
                self._entrar_atrator()

        # --- transição / gestos ---------------------------------------
        if self.transicao is not None:
            self._animar_transicao(dt)
            self.barra.esconder()
        elif tem_mao and mao_nova:
            self._processar_gestos(instante)

        # --- movimento automático -------------------------------------
        if self.modo == ATRATOR:
            self._atualizar_atrator(dt)
        elif (not tem_mao and not self.debug.marcando
              and agora - self.ultimo_tempo_mao > tempos["rotacao_automatica_apos"]):
            self.rot_y_alvo += self.cfg["cena"]["rotacao_automatica"] * dt
            self.rot_x_alvo = lerp(self.rot_x_alvo, 0, min(dt * 2, 1))

        suavidade = min(dt * 10, 1.0)
        self.pivot.rotation_y = lerp(self.pivot.rotation_y, self.rot_y_alvo, suavidade)
        self.inclinacao.rotation_x = lerp(self.inclinacao.rotation_x, self.rot_x_alvo, suavidade)
        camera.z = lerp(camera.z, self.zoom_alvo, min(dt * 8, 1.0))

        # --- hotspots e tutorial ------------------------------------------
        apontando = tem_mao and self.gesto == APONTANDO and self.transicao is None
        self.hotspots.update(self.cursor_tela if apontando else None,
                             mostrar=self.transicao is None)

        self.tutorial.mostrar(
            pode_interagir and not tem_mao
            and agora - self.ultimo_tempo_mao > tempos["tutorial_apos"]
        )

        # --- debug ----------------------------------------------------
        if self.debug.ativo:
            maos_tela = [[self.fundo.imagem_para_tela(p) for p in m.pontos] for m in self.maos]
            indice = next((i for i, m in enumerate(self.maos) if m is self.mao), -1)
            self.debug.atualizar(self._linhas_debug(res, dt), maos_tela, indice)

    def _linhas_debug(self, res, dt):
        c = self.captura
        mao = self.mao
        linhas = [
            f"Render: {1 / max(dt, 1e-4):5.0f} fps",
            f"Câmera: {'conectada' if res.conectada else 'desconectada'}  {c.fps_camera:4.1f} fps",
            f"Detecção: {c.backend}  {c.ms_deteccao:5.1f} ms",
            f"Mãos: {len(self.maos)}  travada: {'sim' if self.seletor.travada else 'não'}",
            f"Gesto: {self.gesto or '-'}",
            f"Palma: {mao.palma:.3f}  Pinça: {mao.pinca:.2f}" if mao else "Palma: -  Pinça: -",
            f"Modo: {self.modo}  Idioma: {self.idiomas.atual}",
            f"Produto: {self.produto.id} ({self.idx + 1}/{len(self.produtos)})",
            f"Rotação: y {self.pivot.rotation_y % 360:5.1f}  x {self.inclinacao.rotation_x:5.1f}"
            f"  Zoom: {camera.z:5.2f}",
        ]
        if c.erro:
            linhas.append(f"ERRO: {c.erro[:70]}")
        return linhas

    # ==================================================================
    # TECLADO
    # ==================================================================

    def input(self, tecla):

        if not self._pronto:
            return

        if tecla == "q" and held_keys["control"] and held_keys["shift"]:
            application.quit()

        elif tecla == "f3":
            self.debug.alternar()

        elif tecla in ("f4", "m"):
            self.debug.alternar_marcacao()
            if self.debug.marcando:
                # Para o produto onde está, para facilitar o clique.
                self.rot_y_alvo = self.pivot.rotation_y
                self.rot_x_alvo = self.inclinacao.rotation_x

        elif tecla == "left mouse down" and self.debug.marcando:
            self.debug.marcar(self.produto)

        elif tecla == "l":
            self.idiomas.proximo()

        elif tecla == "right arrow":
            self.trocar_produto(1)

        elif tecla == "left arrow":
            self.trocar_produto(-1)

        elif tecla == "f11" and not self.cfg["quiosque"]["ativo"]:
            self.definir_tela_cheia(not self.tela_cheia)

        elif tecla == "escape" and self.tela_cheia and not self.cfg["quiosque"]["ativo"]:
            self.definir_tela_cheia(False)

    def definir_tela_cheia(self, ativa: bool):
        """Liga/desliga a tela cheia.

        O estado é guardado aqui porque o valor interno do Ursina
        (window.fullscreen) começa como "sim" mesmo com a janela normal,
        o que faria o F11 alternar fora de sincronia.
        """
        if ativa == self.tela_cheia:
            return

        if not ativa:
            # Tamanho para voltar, caso o app tenha iniciado em tela cheia.
            if getattr(window, "windowed_size", None) is None:
                janela = self.cfg["janela"]
                window.windowed_size = Vec2(janela["largura"], janela["altura"])
            if not hasattr(window, "windowed_position"):
                window.windowed_position = None

        window.fullscreen = ativa
        self.tela_cheia = ativa
        self.log.info("Tela cheia: %s", "sim" if ativa else "não")

    def encerrar(self):
        if getattr(self, "captura", None) is not None:
            self.captura.parar()