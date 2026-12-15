"""Apresentação interativa de produtos 3D controlada por gestos.

    python main.py                 execução normal
    python main.py --quiosque      força o modo quiosque
    python main.py --simular-mao   testa sem webcam (mão simulada pelo mouse)

Configuração: pasta config/ (veja LEIAME.md).
"""

import sys
import faulthandler

# Mostra no terminal onde o programa estava se ele fechar por um erro
# nativo (driver de vídeo, falta de memória...).
faulthandler.enable()

# No Windows, "Produto1" e "produto1" são a mesma pasta, mas o Panda3D
# recusa abrir/gravar arquivos se a grafia não for idêntica à do disco.
from panda3d.core import loadPrcFileData
loadPrcFileData("", "vfs-case-sensitive false")

# Modo interno: preparação de um modelo (.obj/.glb -> cache .bam) em
# processo separado, para a janela principal não travar.
if len(sys.argv) == 4 and sys.argv[1] == "--converter-modelo":
    from apresentacao.produtos import converter_modelo
    converter_modelo(sys.argv[2], sys.argv[3])
    sys.exit(0)


import atexit
from pathlib import Path

from apresentacao.config import configurar_log

BASE_DIR = Path(__file__).resolve().parent
log = configurar_log(BASE_DIR / "logs")


def main():

    from apresentacao.config import Configuracao, ErroConfiguracao

    try:
        cfg = Configuracao(BASE_DIR)
    except ErroConfiguracao as erro:
        log.error("Configuração inválida: %s", erro)
        sys.exit(1)

    quiosque = cfg["quiosque"]
    if "--quiosque" in sys.argv:
        quiosque["ativo"] = True

    simular = "--simular-mao" in sys.argv or cfg["debug"].get("simular_mao_com_mouse", False)

    from ursina import Ursina, application

    application.asset_folder = BASE_DIR

    janela = cfg["janela"]
    opcoes = dict(title=janela["titulo"])

    if quiosque["ativo"]:
        opcoes.update(fullscreen=True, borderless=True, development_mode=False)
    else:
        opcoes.update(
            fullscreen=bool(janela.get("tela_cheia", False)),
            borderless=False,
            size=(janela["largura"], janela["altura"]),
        )

    app = Ursina(**opcoes)

    from ursina import window
    # Contadores e botões de desenvolvimento do Ursina: só no debug (F3).
    if window.editor_ui is not None:
        window.editor_ui.enabled = False

    from apresentacao.app import Apresentacao
    from apresentacao.operacao import aplicar_quiosque, liberar_quiosque

    try:
        apresentacao = Apresentacao(cfg, Path(__file__).resolve(), simular_mao=simular)
    except Exception as erro:
        # Em vez de fechar a janela, mostra o problema na tela.
        log.exception("A apresentação não pôde iniciar: %s", erro)
        from ursina import Text, camera, color
        Text(
            parent=camera.ui, origin=(0, 0), color=color.white, scale=1.1,
            text=f"A apresentação não pôde iniciar:\n\n{erro}\n\n"
                 f"Detalhes em logs/apresentacao.log",
        )
        app.run()
        return

    if quiosque["ativo"]:
        aplicar_quiosque(quiosque)

    def encerrar():
        apresentacao.encerrar()
        liberar_quiosque()
        log.info("Aplicação encerrada.")

    atexit.register(encerrar)

    log.info("Pronto. F3 = debug, L = idioma, Ctrl+Shift+Q = sair.")
    app.run()


if __name__ == "__main__":
    main()