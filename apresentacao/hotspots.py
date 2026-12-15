"""Hotspots: pontos de interesse sobre o produto (painel de controle,
conectores, bornes...). O visitante aponta com o indicador para um
ponto e, depois de um instante (dwell), abre um card explicativo.

As posições ficam em config/produtos.json, no espaço normalizado do
modelo. Para descobrir uma posição, use o painel de debug (F3) e o
modo de marcação (F4): clique no produto e a posição é copiada.
"""


import math

from ursina import camera, Circle, color, Entity, Mesh, time, window

from .interface import MARGEM, PainelTexto, rgb


try:
    from ursina.shaders import unlit_shader as SHADER_SIMPLES
except ImportError:
    SHADER_SIMPLES = None


# As posições em produtos.json são escritas para um produto de tamanho
# 2.5 (o padrão original). Elas são convertidas para o tamanho_padrao em
# uso, então continuam certas se o tamanho dos produtos for alterado.
TAMANHO_REFERENCIA = 2.5


class MarcadorHotspot(Entity):

    def __init__(self, produto, dados, cor, fator=1.0):

        posicao = [float(v) * fator for v in dados.get("posicao", (0, 0, 0))]

        super().__init__(
            parent=produto.entidade,
            position=tuple(posicao),
            model="circle",
            color=cor,
            billboard=True,
            unlit=True,
            always_on_top=True,
        )

        # O marcador fica pendurado no produto. No Ursina 7, uma entidade
        # sem shader herda o do pai (o PBR do produto) e sai escura e
        # texturizada; por isso o shader simples é definido aqui.
        if SHADER_SIMPLES is not None:
            self.shader = SHADER_SIMPLES

        self.dados = dados
        self.produto = produto

        self.miolo = Entity(parent=self, model="circle", color=color.white,
                            scale=0.42, z=-0.01, unlit=True, always_on_top=True)
        self.onda = Entity(parent=self, model=Circle(32, mode="line", thickness=3),
                           color=cor, unlit=True, always_on_top=True)
        if SHADER_SIMPLES is not None:
            self.miolo.shader = SHADER_SIMPLES
            self.onda.shader = SHADER_SIMPLES

        self._fase = (hash(str(dados.get("posicao"))) % 100) / 100
        self.visivel_frente = True
        self.posicao_tela = (0.0, 0.0)

    TAMANHO = 0.055

    def update(self):
        # Mesmo tamanho na tela com qualquer zoom.
        distancia = (self.world_position - camera.world_position).length()
        self.world_scale = self.TAMANHO * distancia / 5.0

        # Onda pulsando: chama a atenção sem poluir.
        self._fase = (self._fase + time.dt * 0.7) % 1.0
        self.onda.scale = 1.0 + self._fase * 1.4
        self.onda.alpha = (1.0 - self._fase) * 0.9


class AnelCursor(Entity):
    """Cursor do dedo indicador, com o progresso do dwell."""

    def __init__(self, cor):

        super().__init__(parent=camera.ui, z=-0.5)

        self.anel = Entity(parent=self, model=Circle(40, mode="line", thickness=3),
                           color=rgb(cor), scale=0.05)
        self.preenchimento = Entity(parent=self, model="circle", color=rgb(cor, 0.55),
                                    scale=0.0)
        self.ponto = Entity(parent=self, model="circle", color=color.white, scale=0.012)
        self.enabled = False

    def mostrar(self, posicao, progresso):
        self.enabled = True
        self.position = (posicao[0], posicao[1], self.z)
        self.preenchimento.scale = 0.05 * min(max(progresso, 0.0), 1.0)

    def esconder(self):
        self.enabled = False


class GerenciadorHotspots:

    TEMPO_FECHAR_SEM_ATENCAO = 7.0

    def __init__(self, idiomas, cfg_interface, cfg_gestos):

        self.idiomas = idiomas
        self.cfg_gestos = cfg_gestos
        self.cor = cfg_interface["cor_destaque"]

        self.card = PainelTexto(cfg_interface, ancora="topo_esquerda",
                                tamanho_titulo=1.3, tamanho_corpo=1.0)
        self.card.definir_alpha(0.0)

        self.linha = Entity(
            parent=camera.ui,
            model=Mesh(vertices=[(0, 0, 0), (0, 0, 0)], mode="line", thickness=2),
            color=rgb(self.cor), z=0.02,
        )
        self.linha.enabled = False

        self.cursor = AnelCursor(self.cor)

        self.produto = None
        self.aberto = None
        self.mirado = None
        self.progresso = 0.0
        self._tempo_sem_atencao = 0.0
        self._alpha_card = 0.0

        idiomas.ao_mudar(self._atualizar_card)

    # ------------------------------------------------------------------

    def criar_marcadores(self, produto, tamanho_padrao=TAMANHO_REFERENCIA):

        fator = float(tamanho_padrao) / TAMANHO_REFERENCIA
        for dados in produto.dados.get("hotspots", []):
            produto.hotspots.append(MarcadorHotspot(produto, dados, rgb(self.cor), fator))

    def definir_produto(self, produto):
        self.fechar()
        self.produto = produto

    def mostrar_marcadores(self, visivel: bool):
        if self.produto:
            for marcador in self.produto.hotspots:
                marcador.visible = visivel and marcador.visivel_frente

    # ------------------------------------------------------------------

    def abrir(self, marcador):
        if marcador is self.aberto:
            return
        self.aberto = marcador
        self._tempo_sem_atencao = 0.0
        self._atualizar_card()

    def fechar(self):
        self.aberto = None
        self.mirado = None
        self.progresso = 0.0

    def _atualizar_card(self):
        if self.aberto is None:
            return
        self.card.definir_texto(
            self.idiomas.escolher(self.aberto.dados.get("titulo")),
            self.idiomas.escolher(self.aberto.dados.get("texto")),
        )
        self.card.posicionar(-window.aspect_ratio / 2 + MARGEM, 0.22)

    # ------------------------------------------------------------------

    def _atualizar_visibilidade(self, mostrar):

        if not self.produto:
            return

        centro = self.produto.entidade.get_position(camera)

        for marcador in self.produto.hotspots:
            # Só mostra os pontos da face voltada para a câmera.
            profundidade = marcador.get_position(camera).z
            marcador.visivel_frente = profundidade < centro.z
            marcador.visible = mostrar and marcador.visivel_frente
            marcador.posicao_tela = tuple(marcador.screen_position)

    def update(self, cursor_tela, mostrar=True):
        """cursor_tela: posição (x, y) do indicador na UI, ou None."""

        dt = time.dt
        self._atualizar_visibilidade(mostrar)

        # --- dwell: apontar e segurar sobre um ponto -------------------
        if cursor_tela is not None and self.produto and mostrar:

            raio = self.cfg_gestos["raio_hotspot_tela"]
            candidatos = [
                (math.dist(m.posicao_tela, cursor_tela), m)
                for m in self.produto.hotspots if m.visivel_frente
            ]
            perto = min(candidatos, key=lambda c: c[0], default=(None, None))

            alvo = perto[1] if perto[0] is not None and perto[0] <= raio else None

            if alvo is not None and alvo is not self.aberto:
                if alvo is self.mirado:
                    self.progresso += dt / self.cfg_gestos["tempo_dwell_hotspot"]
                else:
                    self.mirado, self.progresso = alvo, 0.0
                if self.progresso >= 1.0:
                    self.abrir(alvo)
                    self.progresso = 0.0
            else:
                self.mirado, self.progresso = None, 0.0

            if alvo is not None and alvo is self.aberto:
                self._tempo_sem_atencao = 0.0

            self.cursor.mostrar(cursor_tela, self.progresso)

        else:
            self.mirado, self.progresso = None, 0.0
            self.cursor.esconder()

        # --- card -------------------------------------------------------
        if self.aberto is not None:
            self._tempo_sem_atencao += dt
            if self._tempo_sem_atencao > self.TEMPO_FECHAR_SEM_ATENCAO:
                self.fechar()

        alvo_alpha = 1.0 if (self.aberto is not None and mostrar) else 0.0
        if self._alpha_card != alvo_alpha:
            passo = dt * 5
            self._alpha_card = (min(self._alpha_card + passo, 1.0) if alvo_alpha
                                else max(self._alpha_card - passo, 0.0))
            self.card.definir_alpha(self._alpha_card)

        # Linha ligando o card ao ponto no produto.
        if self.aberto is not None and self.aberto.visivel_frente and self._alpha_card > 0.5:
            inicio = (self.card.x + self.card.largura, self.card.y - min(0.04, self.card.altura / 2))
            fim = self.aberto.posicao_tela
            self.linha.model.vertices = [(*inicio, 0), (*fim, 0)]
            self.linha.model.generate()
            self.linha.enabled = True
        else:
            self.linha.enabled = False