"""Configuração, idiomas e log.

  Configuracao   lê config/config.json, produtos.json e textos.json
                 (chaves ausentes usam os valores padrão)
  Idiomas        idioma atual e escolha do texto certo (pt/en/es)
  configurar_log / obter_log   log no console e em logs/apresentacao.log
"""


import copy
import json
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path


# ======================================================================
# LOG
# ======================================================================
#
# Log no console e em arquivo (logs/apresentacao.log, com rotação).

def configurar_log(pasta_logs: Path) -> logging.Logger:

    log = logging.getLogger("apresentacao")

    if log.handlers:
        return log

    log.setLevel(logging.INFO)

    formato = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s",
        "%H:%M:%S"
    )

    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(formato)
    log.addHandler(console)

    try:
        pasta_logs.mkdir(parents=True, exist_ok=True)

        arquivo = RotatingFileHandler(
            pasta_logs / "apresentacao.log",
            maxBytes=2_000_000,
            backupCount=3,
            encoding="utf-8"
        )
        arquivo.setFormatter(formato)
        log.addHandler(arquivo)

    except OSError as erro:
        log.warning("Não foi possível criar o arquivo de log: %s", erro)

    return log


def obter_log() -> logging.Logger:
    return logging.getLogger("apresentacao")


# ======================================================================
# CONFIGURAÇÃO EXTERNA
# ======================================================================
#
# Leitura da configuração externa (pasta config/).
#
#   config.json   parâmetros da aplicação
#   produtos.json catálogo de produtos (textos por idioma, hotspots, QR)
#   textos.json   textos da interface por idioma
#
# Qualquer chave ausente em config.json usa o valor padrão abaixo,
# então o arquivo pode conter só o que se quer alterar.

PADROES = {
    "idioma_padrao": "pt",
    "idiomas": ["pt", "en", "es"],
    "janela": {
        "titulo": "Apresentação Interativa de Produtos",
        "largura": 1400,
        "altura": 800,
        "tela_cheia": False,
    },
    "quiosque": {
        "ativo": False,
        "manter_tela_ligada": True,
        "esconder_cursor": True,
    },
    "camera": {
        "indice": 0,
        "largura": 1280,
        "altura": 720,
        "usar_mjpg": True,
        "reconectar_segundos": 3.0,
    },
    "fundo": {
        "desfoque": 25,
        "reducao": 4,
        "escurecer": 0.25,
        "cor_sem_camera": [12, 14, 20],
    },
    "deteccao": {
        "backend": "auto",
        "modelo_tasks": "assets/modelos/hand_landmarker.task",
        "max_maos": 3,
        "confianca_deteccao": 0.7,
        "confianca_rastreamento": 0.6,
    },
    "trava_mao": {
        "tamanho_minimo_palma": 0.05,
        "distancia_max_reencontro": 0.18,
        "tempo_perda_trava": 0.7,
        "peso_tamanho": 1.0,
        "peso_centralidade": 0.6,
    },
    "filtro": {
        "min_cutoff": 1.0,
        "beta": 6.0,
        "d_cutoff": 1.0,
    },
    "gestos": {
        "rotacao_y_sens": 300,
        "rotacao_x_sens": 200,
        "rotacao_x_min": -25,
        "rotacao_x_max": 25,
        "zoom_sens": 1.8,
        "zona_morta_xy": 0.0015,
        "zona_morta_zoom": 0.008,
        "punho_fator": 1.0,
        "punho_tempo_confirma": 0.8,
        "punho_cooldown": 1.2,
        "tempo_dwell_hotspot": 0.9,
        "raio_hotspot_tela": 0.06,
    },
    "cena": {
        "tamanho_padrao": 2.5,
        "camera_z": -5.0,
        "zoom_min": -7.5,
        "zoom_max": -2.0,
        "rotacao_automatica": 20,
        "exposicao": 1.6,
        "enviar_para_gpu_no_inicio": True,
    },
    "tempos": {
        "rotacao_automatica_apos": 1.5,
        "tutorial_apos": 4.0,
        "atrator_apos": 30.0,
    },
    "atrator": {
        "ativo": True,
        "tempo_por_produto": 20.0,
        "tempo_por_hotspot": 4.5,
        "alternar_idiomas": True,
    },
    "interface": {
        "fonte": "assets/fontes/marca.ttf",
        "logo": "logo_empresa.png",
        "logo_altura": 0.1,
        "logo_largura_max": 0.42,
        "logo_fundo": "auto",
        "cor_destaque": [255, 196, 0],
        "cor_painel": [255, 255, 255],
        "opacidade_painel": 0.8,
        "mostrar_esqueleto": True,
        "mostrar_qrcode": True,
    },
    "debug": {
        "simular_mao_com_mouse": False,
    },
}


class ErroConfiguracao(Exception):
    pass


def _ler_json(caminho: Path):

    try:
        with open(caminho, encoding="utf-8") as arquivo:
            return json.load(arquivo)

    except FileNotFoundError:
        raise ErroConfiguracao(f"Arquivo não encontrado: {caminho}")

    except json.JSONDecodeError as erro:
        # Mensagem com linha e coluna: erros de vírgula/aspas são
        # os mais comuns ao editar o JSON à mão.
        raise ErroConfiguracao(
            f"Erro no arquivo {caminho.name}, linha {erro.lineno}, "
            f"coluna {erro.colno}: {erro.msg}"
        )


def _mesclar(base: dict, extra: dict) -> dict:

    resultado = copy.deepcopy(base)

    for chave, valor in extra.items():

        if isinstance(valor, dict) and isinstance(resultado.get(chave), dict):
            resultado[chave] = _mesclar(resultado[chave], valor)
        else:
            resultado[chave] = valor

    return resultado


class Configuracao:
    """Acesso à configuração: cfg["camera"]["indice"], cfg.produtos..."""

    def __init__(self, base_dir: Path):

        self.base_dir = base_dir
        pasta = base_dir / "config"

        self.dados = _mesclar(PADROES, _ler_json(pasta / "config.json"))
        self.produtos = _ler_json(pasta / "produtos.json")
        self.textos = _ler_json(pasta / "textos.json")

        if not isinstance(self.produtos, list):
            raise ErroConfiguracao("produtos.json deve conter uma lista [ ... ].")

        obter_log().info(
            "Configuração carregada: %d produto(s) no catálogo.",
            len(self.produtos)
        )

    def __getitem__(self, chave):
        return self.dados[chave]

    def caminho(self, relativo: str) -> Path:
        """Converte um caminho da configuração em caminho absoluto."""
        caminho = Path(relativo)
        return caminho if caminho.is_absolute() else self.base_dir / caminho


# ======================================================================
# IDIOMAS
# ======================================================================
#
# Idiomas: textos da interface e do catálogo.
#
# Um texto do catálogo pode ser uma string simples (igual em todos os
# idiomas) ou um dicionário {"pt": "...", "en": "...", "es": "..."}.

class Idiomas:

    def __init__(self, textos_interface: dict, idiomas: list, padrao: str):

        self.textos = textos_interface
        self.idiomas = idiomas or [padrao]
        self.padrao = padrao if padrao in self.idiomas else self.idiomas[0]
        self.atual = self.padrao
        self._ouvintes = []

    def ao_mudar(self, funcao):
        """Registra uma função chamada sempre que o idioma muda."""
        self._ouvintes.append(funcao)

    def definir(self, idioma: str):

        if idioma not in self.idiomas or idioma == self.atual:
            return

        self.atual = idioma

        obter_log().info("Idioma: %s", idioma)

        for funcao in self._ouvintes:
            funcao()

    def proximo(self):

        i = self.idiomas.index(self.atual)
        self.definir(self.idiomas[(i + 1) % len(self.idiomas)])

    def escolher(self, valor, alternativa: str = "") -> str:
        """Escolhe a versão no idioma atual de um texto do catálogo."""

        if valor is None:
            return alternativa

        if isinstance(valor, str):
            return valor

        if isinstance(valor, dict):
            for idioma in (self.atual, self.padrao, *valor.keys()):
                if valor.get(idioma):
                    return valor[idioma]

        return alternativa

    def t(self, chave: str) -> str:
        """Texto da interface (config/textos.json)."""
        return self.escolher(self.textos.get(chave), chave)