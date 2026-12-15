"""Ferramentas do operador.

  PainelDebug     painel F3 e marcação de hotspots com F4
  aplicar_quiosque / liberar_quiosque   modo quiosque
"""


import json
import sys

from panda3d.core import (
    BitMask32,
    CollisionHandlerQueue,
    CollisionNode,
    CollisionRay,
    CollisionTraverser,
    GeomNode,
)
from ursina import application, camera, color, Entity, mouse, Text, window

from .config import obter_log
from .interface import EsqueletoMao, MARGEM, Painel


# ======================================================================
# PAINEL DE DEBUG (F3) E MARCAÇÃO DE HOTSPOTS (F4)
# ======================================================================
#
# Painel de debug escondido.
#
# F3  liga/desliga o painel (FPS, câmera, detecção, gesto, trava...)
#     e desenha todas as mãos detectadas (as não travadas em vermelho).
# F4  modo de marcação de hotspots: clique no produto com o mouse e a
#     posição é mostrada, registrada no log e copiada para a área de
#     transferência, pronta para colar em config/produtos.json.

class Seletor3D:
    """Raio do mouse contra a geometria visível do produto."""

    def __init__(self):
        self._raio = CollisionRay()
        no = CollisionNode("raio_debug")
        no.addSolid(self._raio)
        no.setFromCollideMask(GeomNode.getDefaultCollideMask())
        no.setIntoCollideMask(BitMask32.allOff())
        self._no = application.base.camera.attachNewNode(no)
        self._fila = CollisionHandlerQueue()
        self._trav = CollisionTraverser("debug")
        self._trav.addCollider(self._no, self._fila)

    def escolher(self, alvo):
        x = mouse.position.x / (window.aspect_ratio / 2)
        y = mouse.position.y / 0.5
        self._raio.setFromLens(application.base.camNode, x, y)
        self._trav.traverse(alvo)
        if self._fila.getNumEntries() == 0:
            return None
        self._fila.sortEntries()
        return self._fila.getEntry(0).getSurfacePoint(alvo)


class PainelDebug(Entity):

    def __init__(self, max_maos, tamanho_padrao=2.5):
        super().__init__(parent=camera.ui, z=-0.8)
        self.ativo = False
        self.marcando = False

        self.painel = Painel(parent=self, cor=(0, 0, 0), opacidade=0.72, raio=0.012, z=0.01)
        self.texto = Text(parent=self, text="", origin=(-0.5, 0.5), scale=0.78,
                          color=color.rgb32(120, 255, 140), z=-0.01)
        self.maos = [
            EsqueletoMao(cor=color.rgb32(255, 80, 80), opacidade=0.8, espessura=2, tamanho_ponto=6)
            for _ in range(max(max_maos, 1))
        ]
        self.marca = Entity(model="sphere", color=color.magenta, scale=0.05,
                            unlit=True, always_on_top=True, enabled=False)
        try:
            from ursina.shaders import unlit_shader
            self.marca.shader = unlit_shader   # não herdar o shader do produto
        except ImportError:
            pass
        self._seletor = None

        # Faixa no topo da tela enquanto a marcação estiver ligada. Fica
        # fora do painel de debug para aparecer mesmo com o F3 desligado.
        self.faixa = Entity(parent=camera.ui, z=-0.9)
        self.faixa_fundo = Painel(parent=self.faixa, cor=(20, 20, 20), opacidade=0.85,
                                  raio=0.012, z=0.01)
        self.faixa_texto = Text(parent=self.faixa, text="", origin=(0, 0.5), scale=0.9,
                                color=color.rgb32(255, 196, 0), z=-0.01)
        self.faixa.enabled = False

        self.enabled = False
        # Posições gravadas no tamanho de referência dos hotspots (2.5),
        # para valerem com qualquer tamanho_padrao.
        self._fator_hotspot = 2.5 / float(tamanho_padrao)

    def alternar(self):
        self.ativo = not self.ativo
        self.enabled = self.ativo
        # A interface de desenvolvimento do Ursina (window.editor_ui) fica
        # sempre desligada: ela traz atalhos próprios (F10 deixa tudo em
        # aramado, F11 conflita com a tela cheia). O FPS já aparece aqui.
        if not self.ativo:
            for esqueleto in self.maos:
                esqueleto.esconder()
        obter_log().info("Painel de debug %s.", "ligado" if self.ativo else "desligado")

    def alternar_marcacao(self):
        self.marcando = not self.marcando
        if self.marcando:
            mouse.visible = True
            self._mostrar_faixa("Clique no ponto do produto onde quer o hotspot.")
        else:
            self.faixa.enabled = False
            self.marca.enabled = False
        obter_log().info("Marcação de hotspots %s.", "ligada (clique no produto)" if self.marcando else "desligada")

    def _mostrar_faixa(self, mensagem):
        self.faixa_texto.text = (
            "MARCAÇÃO DE HOTSPOTS  (F4 ou M para sair)\n" + mensagem
        )
        largura = self.faixa_texto.width * self.faixa_texto.scale_x + 0.04
        altura = self.faixa_texto.height * self.faixa_texto.scale_y + 0.025
        self.faixa_texto.y = -0.0125
        self.faixa_fundo.definir_tamanho(largura, altura)
        self.faixa_fundo.y = -altura / 2
        # Parte de baixo da tela, acima dos indicadores de produto.
        self.faixa.y = -0.5 + 0.075 + altura
        self.faixa.enabled = True

    def marcar(self, produto):
        """Clique do mouse em modo de marcação."""
        if not (self.marcando and produto):
            return
        if self._seletor is None:
            self._seletor = Seletor3D()
        ponto = self._seletor.escolher(produto.entidade)
        if ponto is None:
            obter_log().info("Marcação: o clique não acertou o produto.")
            self._mostrar_faixa("O clique não acertou o produto. Clique sobre ele.")
            return

        self.marca.parent = produto.entidade
        self.marca.position = (ponto.x, ponto.y, ponto.z)
        self.marca.enabled = True

        f = self._fator_hotspot
        trecho = json.dumps({"posicao": [round(ponto.x * f, 3), round(ponto.y * f, 3), round(ponto.z * f, 3)]})
        obter_log().info("Hotspot em %s -> %s", produto.id, trecho)
        try:
            import pyperclip
            pyperclip.copy(trecho)
            copiado = "Copiado (Ctrl+V no produtos.json):"
        except Exception:
            copiado = "Copie do terminal/log:"
        self._mostrar_faixa(f"{copiado}  {trecho}")

    def atualizar(self, linhas, maos_tela, indice_travada):
        if not self.ativo:
            return

        if self.marcando:
            linhas = linhas + ["", "[F4] MARCAÇÃO: clique no produto"]

        self.texto.text = "\n".join(linhas)
        x = -window.aspect_ratio / 2 + MARGEM
        largura = self.texto.width * self.texto.scale_x + 0.03
        altura = self.texto.height * self.texto.scale_y + 0.03
        self.position = (x, 0.5 - MARGEM - 0.14, self.z)
        self.texto.position = (0.015, -0.015)
        self.painel.definir_tamanho(largura, altura)
        self.painel.position = (largura / 2, -altura / 2)

        for i, esqueleto in enumerate(self.maos):
            if i < len(maos_tela) and i != indice_travada:
                esqueleto.atualizar(maos_tela[i])
            else:
                esqueleto.esconder()


# ======================================================================
# MODO QUIOSQUE
# ======================================================================
#
# Modo quiosque: tela cheia, sem bordas, sem cursor, sem botão de
# fechar, tela sempre ligada. Para sair: Ctrl + Shift + Q.
#
# Para reiniciar automaticamente após uma falha e abrir junto com o
# Windows, use iniciar_quiosque.bat (veja LEIAME.md).

_ES_CONTINUOUS = 0x80000000
_ES_SYSTEM_REQUIRED = 0x00000001
_ES_DISPLAY_REQUIRED = 0x00000002


def _estado_execucao(flags):
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(flags)
    except Exception as erro:
        obter_log().warning("Não foi possível ajustar a economia de energia: %s", erro)


def aplicar_quiosque(cfg_quiosque: dict):

    if cfg_quiosque.get("esconder_cursor", True):
        mouse.visible = False

    window.exit_button.visible = False
    window.fps_counter.enabled = False

    if cfg_quiosque.get("manter_tela_ligada", True):
        # Impede que o Windows desligue a tela ou entre em suspensão.
        _estado_execucao(_ES_CONTINUOUS | _ES_SYSTEM_REQUIRED | _ES_DISPLAY_REQUIRED)

    obter_log().info("Modo quiosque ativo (sair: Ctrl + Shift + Q).")


def liberar_quiosque():
    _estado_execucao(_ES_CONTINUOUS)