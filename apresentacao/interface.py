"""Elementos visuais da tela.

  Painel / PainelTexto   painéis de cantos arredondados que se ajustam ao texto
  EsqueletoMao    esqueleto da mão sobre a imagem
  Logo, PainelProduto, PontosNavegacao, BarraPunho, PainelQRCode
  TutorialAnimado  tutorial do modo de espera (mão fantasma)
"""


import math
import os
from pathlib import Path

import numpy as np
from panda3d.core import Texture as PandaTexture

from ursina import (
    application,
    camera,
    color,
    destroy,
    Entity,
    Mesh,
    Quad,
    Text,
    Texture,
    time,
    window,
)

from .config import obter_log
from .maos import (
    CONEXOES,
    misturar_poses,
    POSE_ABERTA,
    POSE_APONTANDO,
    POSE_PINCA,
    POSE_PUNHO,
)
from .produtos import ease_in_out_sine


# ======================================================================
# PAINÉIS E FONTE DA MARCA
# ======================================================================
#
# Componentes básicos da interface: fonte da marca e painéis com
# cantos arredondados que se ajustam ao tamanho do texto.

MARGEM = 0.03


def configurar_fonte(caminho_fonte: Path):
    """Usa a fonte da marca (.ttf/.otf) em todos os textos, se existir.

    O Ursina 7 procura fontes no caminho de busca do Panda3D e o Ursina 8
    em application.fonts_folder; a pasta é registrada nos dois. A fonte é
    testada na hora: se não abrir, o app segue com a fonte padrão.
    """

    log = obter_log()

    if not (caminho_fonte and caminho_fonte.is_file()):
        log.info("Fonte da marca não encontrada (%s); usando a fonte padrão.", caminho_fonte)
        return

    from panda3d.core import Filename, getModelPath

    caminho_fonte = Path(os.path.realpath(caminho_fonte))
    pasta_anterior = application.fonts_folder
    application.fonts_folder = caminho_fonte.parent
    getModelPath().prependDirectory(Filename.fromOsSpecific(str(caminho_fonte.parent)))

    fonte_anterior = Text.default_font
    Text.default_font = caminho_fonte.name

    try:
        teste = Text(text="Aa", enabled=False)
        teste_ok = teste.font is not None
        destroy(teste)
        if not teste_ok:
            raise IOError("fonte vazia")
    except Exception as erro:
        Text.default_font = fonte_anterior
        application.fonts_folder = pasta_anterior
        log.warning("Fonte da marca não pôde ser carregada (%s): %s. Usando a fonte padrão.",
                    caminho_fonte.name, erro)
        return

    log.info("Fonte da marca: %s", caminho_fonte.name)


def rgb(cor, alpha=1.0):
    return color.rgba(cor[0] / 255, cor[1] / 255, cor[2] / 255, alpha)


class Painel(Entity):
    """Retângulo de cantos arredondados (fundo dos textos)."""

    def __init__(self, cor=(255, 255, 255), opacidade=0.8, raio=0.018, **kwargs):

        super().__init__(model=Quad(radius=0.2), **kwargs)

        self.raio = raio
        self.alpha_base = opacidade
        self.color = rgb(cor, opacidade)
        self._tamanho = None

    def definir_tamanho(self, largura, altura):

        largura, altura = max(largura, 0.001), max(altura, 0.001)

        if self._tamanho != (round(largura, 4), round(altura, 4)):
            self._tamanho = (round(largura, 4), round(altura, 4))
            self.model = Quad(
                radius=min(self.raio / altura, 0.5),
                aspect=largura / altura,
            )
            self.scale = (largura, altura)


class PainelTexto(Entity):
    """Painel com título e corpo de texto.

    A posição da entidade é o canto definido em `ancora`
    ("topo_esquerda", "topo_direita", "base_direita"...), então o
    painel cresce para dentro da tela conforme o texto.
    """

    def __init__(self, cfg_interface, tamanho_titulo=1.25, tamanho_corpo=0.95,
                 cor_texto=color.black, largura_minima=0.0, ancora="topo_esquerda",
                 quebra_linha=0, **kwargs):

        super().__init__(parent=camera.ui, **kwargs)

        self.padding = 0.022
        self.espaco = 0.012
        self.largura_minima = largura_minima
        self.ancora = ancora

        self.painel = Painel(
            parent=self,
            cor=cfg_interface["cor_painel"],
            opacidade=cfg_interface["opacidade_painel"],
            z=0.01,
        )

        self.titulo = Text(parent=self, text="", origin=(-0.5, 0.5),
                           scale=tamanho_titulo, color=cor_texto, z=-0.01)
        self.corpo = Text(parent=self, text="", origin=(-0.5, 0.5),
                          scale=tamanho_corpo, color=cor_texto, z=-0.01)

        if quebra_linha:
            self.titulo.wordwrap = quebra_linha
            self.corpo.wordwrap = quebra_linha

        self.largura = 0.0
        self.altura = 0.0
        self._ancora_xy = (0.0, 0.0)

    def _medir(self, texto: Text):
        if not texto.text:
            return 0.0, 0.0
        limites = texto.getTightBounds(self)
        if not limites:
            return 0.0, 0.0
        minimo, maximo = limites
        return maximo.x - minimo.x, texto.height * texto.scale_y

    def definir_texto(self, titulo="", corpo=""):

        self.titulo.text = titulo
        self.corpo.text = corpo

        largura_t, altura_t = self._medir(self.titulo)
        largura_c, altura_c = self._medir(self.corpo)

        espaco = self.espaco if (titulo and corpo) else 0.0

        self.largura = max(largura_t, largura_c, self.largura_minima) + 2 * self.padding
        self.altura = altura_t + espaco + altura_c + 2 * self.padding

        self.titulo.position = (self.padding, -self.padding)
        self.corpo.position = (self.padding, -self.padding - altura_t - espaco)

        self.painel.definir_tamanho(self.largura, self.altura)
        self.painel.position = (self.largura / 2, -self.altura / 2)

        self.posicionar(*self._ancora_xy)

    def posicionar(self, x, y):
        """Coloca o canto `ancora` do painel no ponto (x, y)."""

        self._ancora_xy = (x, y)

        dx = -self.largura if "direita" in self.ancora else 0.0
        dy = self.altura if "base" in self.ancora else 0.0

        if "centro" in self.ancora:
            dx = -self.largura / 2

        self.position = (x + dx, y + dy, self.z)

    def definir_alpha(self, alpha):
        self.painel.alpha = self.painel.alpha_base * alpha
        self.titulo.alpha = alpha
        self.corpo.alpha = alpha
        self.enabled = alpha > 0.01


# ======================================================================
# ESQUELETO DA MÃO
# ======================================================================
#
# Esqueleto da mão desenhado sobre a imagem: mostra ao visitante que
# a mão dele está sendo reconhecida. Também usado pela "mão fantasma"
# animada do tutorial.

class EsqueletoMao(Entity):

    def __init__(self, cor=color.white, opacidade=0.55, espessura=3, tamanho_ponto=8, **kwargs):

        super().__init__(parent=kwargs.pop("parent", camera.ui), **kwargs)

        self.opacidade = opacidade
        self._alpha = 0.0
        self._alpha_alvo = 0.0

        self.linhas = Entity(
            parent=self,
            model=Mesh(vertices=[(0, 0, 0)] * (2 * len(CONEXOES)), mode="line", thickness=espessura),
            color=cor,
        )
        self.pontos = Entity(
            parent=self,
            model=Mesh(vertices=[(0, 0, 0)] * 21, mode="point", thickness=tamanho_ponto,
                       render_points_in_3d=False),
            color=cor,
        )
        self._aplicar_alpha()

    def atualizar(self, pontos_tela):
        """pontos_tela: 21 pontos (x, y) já em coordenadas da UI."""

        self.linhas.model.vertices = [
            (*pontos_tela[i], 0) for conexao in CONEXOES for i in conexao
        ]
        self.linhas.model.generate()

        self.pontos.model.vertices = [(x, y, 0) for x, y in pontos_tela]
        self.pontos.model.generate()

        self._alpha_alvo = 1.0

    def esconder(self):
        self._alpha_alvo = 0.0

    def _aplicar_alpha(self):
        a = self._alpha * self.opacidade
        self.linhas.alpha = a
        self.pontos.alpha = a
        self.visible = self._alpha > 0.01

    def update(self):
        if abs(self._alpha - self._alpha_alvo) > 0.001:
            passo = time.dt * 6
            if self._alpha < self._alpha_alvo:
                self._alpha = min(self._alpha + passo, self._alpha_alvo)
            else:
                self._alpha = max(self._alpha - passo, self._alpha_alvo)
            self._aplicar_alpha()


# ======================================================================
# ELEMENTOS FIXOS DA TELA
# ======================================================================
#
# Elementos fixos da tela: logo, painel do produto, indicadores de
# navegação, barra do gesto de punho e QR Code.

try:
    import qrcode
except ImportError:
    qrcode = None


def _logo_escura(caminho: Path) -> bool:
    """True se a parte visível da logo for escura (precisa de fundo claro)."""
    try:
        from PIL import Image
        imagem = Image.open(caminho).convert("RGBA")
        imagem.thumbnail((96, 96))
        pixels = np.asarray(imagem, dtype=np.float32) / 255.0
        visiveis = pixels[pixels[..., 3] > 0.5]
        if len(visiveis) == 0 or (pixels[..., 3] > 0.5).all():
            return False          # sem transparência: a logo já tem o próprio fundo
        luminancia = visiveis[:, :3] @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
        return float(luminancia.mean()) < 0.45
    except Exception as erro:
        obter_log().warning("Não foi possível analisar a logo: %s", erro)
        return False


class Logo(Entity):
    """Logo no canto superior esquerdo.

    config.json, seção "interface":
      logo_altura       altura na tela (padrão 0.10; a tela tem altura 1)
      logo_largura_max  largura máxima, para logos muito largas (0.42)
      logo_fundo        "auto" (cartão claro só se a logo for escura),
                        true (sempre) ou false (nunca)
    """

    PADDING = 0.014

    def __init__(self, caminho: Path, cfg_interface: dict):

        super().__init__(parent=camera.ui)

        self.altura = float(cfg_interface.get("logo_altura", 0.1))
        self.largura_max = float(cfg_interface.get("logo_largura_max", 0.42))
        self.imagem = Entity(parent=self, model="quad")
        self.fundo = None
        self.enabled = False

        if not caminho.is_file():
            obter_log().warning("Logo não encontrada: %s", caminho)
            return

        textura = Texture(caminho)
        self.imagem.texture = textura

        # Mipmaps + filtro anisotrópico: a logo fica nítida mesmo quando o
        # arquivo é bem maior que o espaço na tela (sem serrilhado).
        panda = textura._texture
        panda.setMinfilter(PandaTexture.FT_linear_mipmap_linear)
        panda.setMagfilter(PandaTexture.FT_linear)
        panda.setAnisotropicDegree(8)
        panda.setWrapU(PandaTexture.WM_clamp)
        panda.setWrapV(PandaTexture.WM_clamp)

        self.proporcao = textura.width / max(textura.height, 1)

        modo_fundo = cfg_interface.get("logo_fundo", "auto")
        if modo_fundo is True or (modo_fundo == "auto" and _logo_escura(caminho)):
            self.fundo = Painel(parent=self, cor=cfg_interface["cor_painel"],
                                opacidade=0.92, raio=0.016, z=0.01)

        self.enabled = True
        obter_log().info(
            "Logo: %dx%d px%s.", textura.width, textura.height,
            ", com cartão de fundo" if self.fundo else "",
        )

    def posicionar(self):

        if not self.enabled:
            return

        altura = self.altura
        largura = altura * self.proporcao
        if largura > self.largura_max:
            largura = self.largura_max
            altura = largura / self.proporcao

        borda = self.PADDING if self.fundo else 0.0

        self.imagem.scale = (largura, altura)
        if self.fundo:
            self.fundo.definir_tamanho(largura + 2 * borda, altura + 2 * borda)

        self.position = (
            -window.aspect_ratio / 2 + MARGEM + borda + largura / 2,
            0.5 - MARGEM - borda - altura / 2,
        )


class PainelProduto(PainelTexto):
    """Nome, descrição e dicas de controle (lado direito)."""

    def __init__(self, idiomas, cfg_interface):
        super().__init__(cfg_interface, ancora="topo_direita", tamanho_titulo=1.6,
                         tamanho_corpo=0.95, largura_minima=0.3)
        self.idiomas = idiomas
        self.produto = None
        self.dicas = Text(parent=self, text="", origin=(-0.5, 0.5), scale=0.8,
                          color=color.rgb32(55, 55, 55), z=-0.01)

    def mostrar_produto(self, produto):
        self.produto = produto
        self.atualizar()

    def atualizar(self):
        if not self.produto:
            return
        dados = self.produto.dados
        self.dicas.text = self.idiomas.t("dica_controles")
        self.definir_texto(
            self.idiomas.escolher(dados.get("nome"), dados["id"]),
            self.idiomas.escolher(dados.get("descricao")),
        )
        # As dicas entram abaixo do corpo, dentro do mesmo painel.
        altura_dicas = self.dicas.height * self.dicas.scale_y
        largura_dicas = 0.0
        limites = self.dicas.getTightBounds(self)
        if limites:
            largura_dicas = limites[1].x - limites[0].x
        self.dicas.position = (self.padding, -self.altura + self.padding * 0.4)
        self.largura = max(self.largura, largura_dicas + 2 * self.padding)
        self.altura += altura_dicas + self.padding * 0.9
        self.painel.definir_tamanho(self.largura, self.altura)
        self.painel.position = (self.largura / 2, -self.altura / 2)
        self.posicionar(window.aspect_ratio / 2 - MARGEM, 0.5 - MARGEM)

    def definir_alpha(self, alpha):
        super().definir_alpha(alpha)
        self.dicas.alpha = alpha


class PontosNavegacao(Entity):

    def __init__(self, quantidade, cor_destaque):
        super().__init__(parent=camera.ui, y=-0.465)
        self.cor = rgb(cor_destaque)
        espaco = 0.04
        inicio = -(quantidade - 1) * espaco / 2
        self.pontos = [
            Entity(parent=self, model="circle", x=inicio + i * espaco, scale=0.014)
            for i in range(quantidade)
        ]
        self.selecionar(0)

    def selecionar(self, indice):
        for i, ponto in enumerate(self.pontos):
            ativo = i == indice
            ponto.color = self.cor if ativo else color.rgba(1, 1, 1, 0.45)
            ponto.scale = 0.02 if ativo else 0.013


class BarraPunho(Entity):
    """Progresso do gesto de punho (segurar para trocar)."""

    LARGURA = 0.3

    def __init__(self, idiomas, cfg_interface):
        super().__init__(parent=camera.ui, y=-0.39)
        self.idiomas = idiomas
        self.fundo = Painel(parent=self, cor=(30, 30, 30), opacidade=0.75, raio=0.008)
        self.fundo.definir_tamanho(self.LARGURA, 0.016)
        self.preenchimento = Painel(parent=self, cor=cfg_interface["cor_destaque"],
                                    opacidade=1.0, raio=0.006, z=-0.01)
        self.texto = Text(parent=self, text="", origin=(0, 0), y=0.03, scale=0.95,
                          color=color.white)
        self.esconder()

    def mostrar(self, progresso):
        self.enabled = True
        self.texto.text = self.idiomas.t("segure_para_trocar")
        largura = max(self.LARGURA * min(progresso, 1.0), 0.012)
        self.preenchimento.definir_tamanho(largura, 0.012)
        self.preenchimento.x = -self.LARGURA / 2 + largura / 2

    def esconder(self):
        self.enabled = False


class PainelQRCode(Entity):
    """QR Code do produto (página do produto ou formulário de lead)."""

    TAMANHO = 0.15

    def __init__(self, idiomas, cfg_interface):
        super().__init__(parent=camera.ui)
        self.idiomas = idiomas
        self.ativo = bool(cfg_interface.get("mostrar_qrcode", True))
        self._cache = {}

        if qrcode is None and self.ativo:
            obter_log().warning("Pacote 'qrcode' não instalado: QR Code desativado (pip install qrcode).")
            self.ativo = False

        self.painel = Painel(parent=self, cor=(255, 255, 255), opacidade=0.95, raio=0.014, z=0.01)
        self.imagem = Entity(parent=self, model="quad", scale=self.TAMANHO)
        self.legenda = Text(parent=self, text="", origin=(0, 0.5), scale=0.85,
                            color=color.black, z=-0.01)
        self.enabled = False
        self.url = ""

    def _textura(self, url):
        """Textura do QR Code montada direto no Panda3D (pixel a pixel),
        sem depender do Pillow nem da versão do Ursina."""

        if url not in self._cache:
            qr = qrcode.QRCode(border=2, error_correction=qrcode.constants.ERROR_CORRECT_M)
            qr.add_data(url)
            qr.make(fit=True)

            matriz = np.array(qr.get_matrix(), dtype=bool)       # True = módulo preto
            pixels = np.where(matriz, 0, 255).astype(np.uint8)
            pixels = np.ascontiguousarray(np.flipud(pixels))       # a textura começa por baixo
            lado = pixels.shape[0]
            rgb = np.ascontiguousarray(np.repeat(pixels[:, :, None], 3, axis=2))

            textura = PandaTexture(f"qrcode_{len(self._cache)}")
            textura.setup2dTexture(lado, lado, PandaTexture.T_unsigned_byte, PandaTexture.F_rgb)
            textura.setRamImageAs(rgb.tobytes(), "RGB")
            textura.setMinfilter(PandaTexture.FT_nearest)          # módulos nítidos
            textura.setMagfilter(PandaTexture.FT_nearest)
            textura.setWrapU(PandaTexture.WM_clamp)
            textura.setWrapV(PandaTexture.WM_clamp)

            self._cache[url] = textura
            obter_log().info("QR Code gerado (%dx%d módulos): %s", lado, lado, url)

        return self._cache[url]

    def mostrar_produto(self, produto):
        self.url = self.idiomas.escolher(produto.dados.get("qrcode"), "") if produto else ""
        self.atualizar()

    def atualizar(self):
        if not self.ativo or not self.url:
            self.enabled = False
            return

        # Aplicada no modelo, não na entidade: no Ursina 7 o modelo tem um
        # ajuste de textura próprio que anularia a da entidade (QR branco).
        self.imagem.model.setTextureOff(False)
        self.imagem.model.setTexture(self._textura(self.url), 1)
        self.legenda.text = self.idiomas.t("qrcode_legenda")

        padding = 0.014
        largura = max(self.TAMANHO, self.legenda.width * self.legenda.scale_x) + 2 * padding
        altura_legenda = self.legenda.height * self.legenda.scale_y
        altura = self.TAMANHO + altura_legenda + 3 * padding

        self.painel.definir_tamanho(largura, altura)
        self.imagem.y = altura / 2 - padding - self.TAMANHO / 2
        self.legenda.y = self.imagem.y - self.TAMANHO / 2 - padding * 0.6

        self.position = (
            window.aspect_ratio / 2 - MARGEM - largura / 2,
            -0.5 + MARGEM + altura / 2,
        )
        self.enabled = True


# ======================================================================
# TUTORIAL ANIMADO
# ======================================================================
#
# Tutorial animado do modo de espera.
#
# Uma "mão fantasma" (o mesmo esqueleto que aparece sobre a mão real)
# demonstra cada gesto em sequência, com o texto no idioma atual.
# Não depende de imagens ou vídeos externos.

def _deslocar(pose, dx=0.0, dy=0.0):
    return [(x + dx, y + dy) for x, y in pose]


def _anim_girar(t):
    return _deslocar(POSE_ABERTA, dx=math.sin(t * 2 * math.pi) * 0.9)


def _anim_zoom(t):
    return misturar_poses(POSE_ABERTA, POSE_PINCA, ease_in_out_sine(abs(math.sin(t * 2 * math.pi))))


def _anim_apontar(t):
    return _deslocar(POSE_APONTANDO, dx=math.sin(t * 2 * math.pi) * 0.25, dy=math.cos(t * 2 * math.pi) * 0.12)


def _anim_punho(t):
    # aberta -> fecha -> segura -> abre
    if t < 0.3:
        fator = ease_in_out_sine(t / 0.3)
    elif t < 0.75:
        fator = 1.0
    else:
        fator = 1.0 - ease_in_out_sine((t - 0.75) / 0.25)
    return misturar_poses(POSE_ABERTA, POSE_PUNHO, fator)


PASSOS = (
    ("tutorial_girar", _anim_girar),
    ("tutorial_zoom", _anim_zoom),
    ("tutorial_apontar", _anim_apontar),
    ("tutorial_punho", _anim_punho),
)


class TutorialAnimado(Entity):

    DURACAO_PASSO = 3.6
    ESCALA_MAO = 0.115

    def __init__(self, idiomas, cfg_interface):

        super().__init__(parent=camera.ui)

        self.idiomas = idiomas
        self.cor_destaque = cfg_interface["cor_destaque"]

        self.painel = PainelTexto(cfg_interface, ancora="base_esquerda",
                                  tamanho_titulo=1.35, tamanho_corpo=1.0)
        self.mao = EsqueletoMao(cor=rgb(self.cor_destaque), opacidade=0.95,
                                espessura=5, tamanho_ponto=9)

        self._t = 0.0
        self._passo = -1
        self._alpha = 0.0
        self._ativo = False
        self.painel.definir_alpha(0.0)

    def mostrar(self, ativo: bool):
        if ativo and not self._ativo:
            self._t = 0.0
            self._passo = -1
        self._ativo = ativo

    def atualizar_textos(self):
        if self._passo >= 0:
            self.painel.definir_texto(
                self.idiomas.t("convite"),
                self.idiomas.t(PASSOS[self._passo][0]),
            )
            self._posicionar()

    def _posicionar(self):
        x = -window.aspect_ratio / 2 + MARGEM
        self.painel.posicionar(x, -0.5 + MARGEM)
        self._centro_mao = (
            x + 0.08,
            -0.5 + MARGEM + self.painel.altura + 0.03,
        )

    def update(self):

        alvo = 1.0 if self._ativo else 0.0
        if self._alpha != alvo:
            passo = time.dt * (2.0 if self._ativo else 4.0)
            self._alpha = min(self._alpha + passo, 1.0) if self._ativo else max(self._alpha - passo, 0.0)
            self.painel.definir_alpha(self._alpha)

        if self._alpha <= 0.0:
            self.mao.esconder()
            return

        self._t += time.dt
        passo = int(self._t / self.DURACAO_PASSO) % len(PASSOS)

        if passo != self._passo:
            self._passo = passo
            self.atualizar_textos()

        t_local = (self._t % self.DURACAO_PASSO) / self.DURACAO_PASSO
        pose = PASSOS[passo][1](t_local)

        cx, cy = self._centro_mao
        s = self.ESCALA_MAO
        self.mao.atualizar([(cx + 0.06 + x * s, cy + y * s) for x, y in pose])