"""Tudo o que vem da webcam.

  criar_detector  MediaPipe: API clássica (solutions) ou nova (tasks)
  CapturaMaos     thread que lê a câmera, detecta as mãos e prepara o
                  fundo desfocado, publicando só o resultado mais recente
  FundoWebcam     mostra o fundo atrás do produto e converte pontos da
                  câmera para coordenadas da tela
"""


import math
import threading
import time

import cv2
import mediapipe as mp
import numpy as np
from panda3d.core import Texture as PandaTexture
from ursina import camera, color, Entity, window

from .config import obter_log


# ======================================================================
# DETECTOR DE MÃOS (MEDIAPIPE)
# ======================================================================
#
# Detecção de mãos com MediaPipe, compatível com as duas APIs.
#
#   solutions  API antiga (mp.solutions.hands). Funciona nas versões
#              do MediaPipe que ainda a incluem (a que você usa hoje).
#   tasks      API nova (HandLandmarker). Necessária nas versões
#              recentes, em que mp.solutions foi removido. Precisa do
#              arquivo do modelo:
#              https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task
#              salvo em assets/modelos/hand_landmarker.task
#
# Com "backend": "auto" usa solutions quando existir e tasks caso
# contrário. Os dois devolvem o mesmo formato: uma lista de mãos,
# cada uma com 21 pontos (x, y) normalizados.

URL_MODELO_TASKS = (
    "https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
    "hand_landmarker/float16/latest/hand_landmarker.task"
)


def _tem_solutions() -> bool:
    try:
        return hasattr(mp, "solutions") and hasattr(mp.solutions, "hands")
    except Exception:
        return False


class DetectorSolutions:

    nome = "solutions"

    def __init__(self, cfg: dict):

        self._hands = mp.solutions.hands.Hands(
            static_image_mode=False,
            max_num_hands=cfg["max_maos"],
            model_complexity=0,
            min_detection_confidence=cfg["confianca_deteccao"],
            min_tracking_confidence=cfg["confianca_rastreamento"],
        )

    def processar(self, rgb):

        resultado = self._hands.process(rgb)

        if not resultado.multi_hand_landmarks:
            return []

        return [
            [(p.x, p.y) for p in mao.landmark]
            for mao in resultado.multi_hand_landmarks
        ]

    def fechar(self):
        self._hands.close()


class DetectorTasks:

    nome = "tasks"

    def __init__(self, cfg: dict, caminho_modelo):

        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision

        opcoes = vision.HandLandmarkerOptions(
            base_options=mp_python.BaseOptions(
                model_asset_path=str(caminho_modelo)
            ),
            running_mode=vision.RunningMode.VIDEO,
            num_hands=cfg["max_maos"],
            min_hand_detection_confidence=cfg["confianca_deteccao"],
            min_hand_presence_confidence=cfg["confianca_deteccao"],
            min_tracking_confidence=cfg["confianca_rastreamento"],
        )

        self._detector = vision.HandLandmarker.create_from_options(opcoes)
        self._ultimo_ms = 0

    def processar(self, rgb):

        # O modo VIDEO exige carimbos de tempo sempre crescentes.
        agora_ms = max(int(time.monotonic() * 1000), self._ultimo_ms + 1)
        self._ultimo_ms = agora_ms

        imagem = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)

        resultado = self._detector.detect_for_video(imagem, agora_ms)

        return [
            [(p.x, p.y) for p in mao]
            for mao in (resultado.hand_landmarks or [])
        ]

    def fechar(self):
        self._detector.close()


def criar_detector(cfg: dict, caminho_modelo_tasks):

    backend = cfg.get("backend", "auto")
    log = obter_log()

    if backend in ("auto", "solutions") and _tem_solutions():
        log.info("Detector de mãos: MediaPipe solutions (API clássica).")
        return DetectorSolutions(cfg)

    if backend == "solutions":
        log.warning(
            "Esta versão do MediaPipe não tem mp.solutions; "
            "tentando a API nova (tasks)."
        )

    if not caminho_modelo_tasks.is_file():
        raise RuntimeError(
            "A versão instalada do MediaPipe exige a API nova (tasks), "
            f"mas o modelo não foi encontrado em {caminho_modelo_tasks}. "
            f"Baixe-o em {URL_MODELO_TASKS} e salve nesse caminho."
        )

    log.info("Detector de mãos: MediaPipe tasks (HandLandmarker).")
    return DetectorTasks(cfg, caminho_modelo_tasks)


# ======================================================================
# CAPTURA DA WEBCAM (THREAD)
# ======================================================================
#
# Captura da webcam e detecção das mãos em uma thread separada.
#
# A renderização 3D não espera a câmera nem o MediaPipe: a thread
# publica só o resultado mais recente (imagem de fundo já reduzida e
# desfocada + mãos detectadas) e o loop principal lê quando quiser.

class ResultadoCaptura:

    __slots__ = ("conectada", "fundo", "maos", "frame_id", "instante")

    def __init__(self, conectada=False, fundo=None, maos=(), frame_id=0, instante=0.0):
        self.conectada = conectada
        self.fundo = fundo          # imagem BGR reduzida (pronta para o fundo)
        self.maos = maos            # lista de mãos: 21 pontos (x, y) cada
        self.frame_id = frame_id    # muda a cada frame novo
        self.instante = instante    # time.time() da captura


class CapturaMaos:

    def __init__(self, cfg_camera, cfg_fundo, cfg_deteccao, caminho_modelo_tasks):

        self.cfg_camera = cfg_camera
        self.cfg_fundo = cfg_fundo
        self.cfg_deteccao = cfg_deteccao
        self.caminho_modelo_tasks = caminho_modelo_tasks

        self._lock = threading.Lock()
        self._parar = threading.Event()
        self._resultado = ResultadoCaptura()
        self._frame_id = 0

        # Métricas para o painel de debug.
        self.fps_camera = 0.0
        self.ms_deteccao = 0.0
        self.backend = "-"
        self.erro = None

        self._thread = threading.Thread(target=self._loop, name="CapturaMaos", daemon=True)

    # ------------------------------------------------------------------

    def iniciar(self):
        self._thread.start()

    def parar(self):
        self._parar.set()
        if self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def ler(self) -> ResultadoCaptura:
        with self._lock:
            return self._resultado

    # ------------------------------------------------------------------

    def _abrir_camera(self):

        cfg = self.cfg_camera
        camera = cv2.VideoCapture(cfg["indice"])

        if not camera.isOpened():
            camera.release()
            obter_log().warning("Câmera %s não encontrada.", cfg["indice"])
            return None

        if cfg.get("usar_mjpg"):
            # Sem MJPG, muitas webcams USB não passam de 5-10 fps em 720p.
            camera.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))

        camera.set(cv2.CAP_PROP_FRAME_WIDTH, cfg["largura"])
        camera.set(cv2.CAP_PROP_FRAME_HEIGHT, cfg["altura"])
        camera.set(cv2.CAP_PROP_BUFFERSIZE, 1)

        obter_log().info(
            "Câmera conectada: %dx%d.",
            int(camera.get(cv2.CAP_PROP_FRAME_WIDTH)),
            int(camera.get(cv2.CAP_PROP_FRAME_HEIGHT)),
        )

        return camera

    def _preparar_fundo(self, frame):

        # Reduz, desfoca e escurece. Uma imagem pequena desfocada fica
        # igual a uma grande na tela (a GPU amplia suavemente) e custa
        # bem menos para enviar a cada frame.
        cfg = self.cfg_fundo
        reducao = max(int(cfg["reducao"]), 1)

        altura, largura = frame.shape[:2]
        fundo = cv2.resize(
            frame,
            (max(largura // reducao, 1), max(altura // reducao, 1)),
            interpolation=cv2.INTER_AREA,
        )

        nucleo = int(cfg["desfoque"]) // reducao
        if nucleo >= 2:
            nucleo += 1 - nucleo % 2   # o núcleo precisa ser ímpar
            fundo = cv2.GaussianBlur(fundo, (nucleo, nucleo), 0)

        escurecer = float(cfg["escurecer"])
        if escurecer > 0:
            fundo = cv2.convertScaleAbs(fundo, alpha=1.0 - escurecer, beta=0)

        return fundo

    def _publicar(self, **campos):
        with self._lock:
            self._resultado = ResultadoCaptura(**campos)

    def _loop(self):

        log = obter_log()

        try:
            detector = criar_detector(self.cfg_deteccao, self.caminho_modelo_tasks)
            self.backend = detector.nome
        except Exception as erro:
            self.erro = str(erro)
            log.error("Detector de mãos indisponível: %s", erro)
            detector = None

        camera = None
        espera = float(self.cfg_camera["reconectar_segundos"])
        contagem, inicio_contagem = 0, time.time()

        try:
            while not self._parar.is_set():

                if camera is None:
                    camera = self._abrir_camera()
                    if camera is None:
                        self._publicar(conectada=False, frame_id=self._frame_id)
                        self._parar.wait(espera)
                        continue

                ok, frame = camera.read()

                if not ok:
                    log.warning("Falha na leitura da câmera; tentando reconectar.")
                    camera.release()
                    camera = None
                    self._publicar(conectada=False, frame_id=self._frame_id)
                    self._parar.wait(espera)
                    continue

                instante = time.time()

                # Espelhado: o visitante se vê como num espelho.
                frame = cv2.flip(frame, 1)

                maos = []
                if detector is not None:
                    inicio = time.perf_counter()
                    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                    rgb.flags.writeable = False
                    maos = detector.processar(rgb)
                    self.ms_deteccao = (time.perf_counter() - inicio) * 1000

                fundo = self._preparar_fundo(frame)

                self._frame_id += 1
                self._publicar(
                    conectada=True,
                    fundo=fundo,
                    maos=maos,
                    frame_id=self._frame_id,
                    instante=instante,
                )

                contagem += 1
                if instante - inicio_contagem >= 1.0:
                    self.fps_camera = contagem / (instante - inicio_contagem)
                    contagem, inicio_contagem = 0, instante

        except Exception as erro:
            log.exception("Erro na thread de captura: %s", erro)

        finally:
            if camera is not None:
                camera.release()
            if detector is not None:
                detector.fechar()
            self._publicar(conectada=False, frame_id=self._frame_id)


# ======================================================================
# FUNDO DA WEBCAM
# ======================================================================
#
# Fundo da apresentação: imagem da webcam (já desfocada) atrás do
# produto, recortada para preencher a janela sem distorcer.
#
# Também converte pontos da imagem da câmera (mãos) para coordenadas
# da interface, usando o mesmo recorte: assim o esqueleto da mão fica
# exatamente sobre a mão no fundo.

class FundoWebcam:

    DISTANCIA = 20

    def __init__(self, cor_sem_camera):

        self.quad = Entity(
            parent=camera,
            model="quad",
            position=(0, 0, self.DISTANCIA),
            color=color.white,
            double_sided=True,
            unlit=True,
        )
        self.quad.visible = False

        window.color = color.rgb32(*cor_sem_camera)

        self._textura = None
        self._aspecto = None

        # Recorte atual, em coordenadas normalizadas da imagem:
        # (x0, y0, largura, altura). Padrão: imagem 16:9 inteira.
        self.recorte = (0.0, 0.0, 1.0, 1.0)
        self._proporcao_imagem = 16 / 9

        self.ajustar_tamanho()

    # ------------------------------------------------------------------

    def ajustar_tamanho(self):

        fov_h, fov_v = (float(v) for v in camera.lens.getFov())

        self.quad.scale = (
            2 * self.DISTANCIA * math.tan(math.radians(fov_h / 2)),
            2 * self.DISTANCIA * math.tan(math.radians(fov_v / 2)),
        )
        self._aspecto = window.aspect_ratio
        self._calcular_recorte()

    def _calcular_recorte(self):

        tela = max(window.aspect_ratio, 0.1)
        imagem = self._proporcao_imagem

        if imagem > tela:
            largura = tela / imagem
            self.recorte = ((1 - largura) / 2, 0.0, largura, 1.0)
        else:
            altura = imagem / tela
            self.recorte = (0.0, (1 - altura) / 2, 1.0, altura)

    def esconder(self):
        self.quad.visible = False

    def atualizar(self, imagem_bgr):

        if abs(window.aspect_ratio - (self._aspecto or 0)) > 0.001:
            self.ajustar_tamanho()

        altura, largura = imagem_bgr.shape[:2]

        if abs(largura / altura - self._proporcao_imagem) > 0.001:
            self._proporcao_imagem = largura / altura
            self._calcular_recorte()

        x0, y0, w, h = self.recorte
        px0, py0 = int(x0 * largura), int(y0 * altura)
        pw, ph = max(int(w * largura), 1), max(int(h * altura), 1)
        recortada = imagem_bgr[py0:py0 + ph, px0:px0 + pw]

        rgba = cv2.cvtColor(recortada, cv2.COLOR_BGR2RGBA)
        rgba = np.ascontiguousarray(cv2.flip(rgba, 0))

        alt, larg = rgba.shape[:2]

        if (
            self._textura is None
            or self._textura.getXSize() != larg
            or self._textura.getYSize() != alt
        ):
            self._textura = PandaTexture("fundo_webcam")
            self._textura.setup2dTexture(larg, alt, PandaTexture.T_unsigned_byte, PandaTexture.F_rgba)
            self._textura.setMinfilter(PandaTexture.FT_linear)
            self._textura.setMagfilter(PandaTexture.FT_linear)
            self._textura.setWrapU(PandaTexture.WM_clamp)
            self._textura.setWrapV(PandaTexture.WM_clamp)
            self.quad.model.setTexture(self._textura, 1)

        self._textura.setRamImageAs(rgba.tobytes(), "RGBA")
        self.quad.visible = True

    # ------------------------------------------------------------------

    def imagem_para_tela(self, ponto):
        """(x, y) normalizado na imagem da câmera -> coordenadas da UI."""

        x0, y0, w, h = self.recorte
        aspecto = window.aspect_ratio

        return (
            ((ponto[0] - x0) / w - 0.5) * aspecto,
            0.5 - (ponto[1] - y0) / h,
        )

    def tela_para_imagem(self, ponto):
        """Inverso de imagem_para_tela (usado na simulação com mouse)."""

        x0, y0, w, h = self.recorte
        aspecto = window.aspect_ratio

        return (
            (ponto[0] / aspecto + 0.5) * w + x0,
            (0.5 - ponto[1]) * h + y0,
        )
