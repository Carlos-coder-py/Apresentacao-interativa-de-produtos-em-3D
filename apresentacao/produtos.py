"""Produtos 3D: catálogo, carregamento, material e animações.

  validar_catalogo / criar_produto   OBJ (+texturas) ou GLB, com cache .bam
  Produto3D       produto carregado, com animações de entrada e saída
  criar_shader_pbr  material PBR (GLSL)
  ease_* / angulo_mais_proximo      curvas de animação
"""


import math
import os
import subprocess
import sys
import time
from pathlib import Path

from panda3d.core import (
    Filename,
    Loader as PandaLoader,
    LVecBase2f,
    LVecBase3f,
    LVecBase4f,
    MaterialAttrib,
    NodePath,
    ShaderAttrib,
    Texture as PandaTexture,
    TextureAttrib,
    TextureStage,
    TransparencyAttrib,
)
from ursina import Entity, Shader, Texture

from .config import obter_log


# ======================================================================
# CURVAS DE ANIMAÇÃO
# ======================================================================
#
# Curvas de suavização (easing) usadas nas animações.

def ease_out_cubic(t):
    t = min(max(t, 0.0), 1.0)
    return 1 - (1 - t) ** 3


def ease_in_cubic(t):
    t = min(max(t, 0.0), 1.0)
    return t ** 3


def ease_in_out_sine(t):
    t = min(max(t, 0.0), 1.0)
    return -(math.cos(math.pi * t) - 1) / 2


def ease_out_back(t, s=1.70158):
    t = min(max(t, 0.0), 1.0) - 1
    return t * t * ((s + 1) * t + s) + 1


def angulo_mais_proximo(atual, alvo):
    """Equivalente de `alvo` (±360°) mais próximo de `atual`,
    para girar pelo caminho mais curto."""
    return atual + ((alvo - atual + 180) % 360 - 180)


# ======================================================================
# SHADER PBR
# ======================================================================
#
# Shader PBR (metallic/roughness) usado em todos os produtos.
#
# Entradas por objeto ou por material:
#   basecolor_tex, emissive_tex   texturas de cor, marcadas como sRGB
#                                 (a GPU converte para linear ao ler)
#   metallic_tex, roughness_tex   lidas pelos canais canal_metal/canal_rough
#                                   .obj  -> canal R de cada textura
#                                   glTF  -> uma textura: G = rough, B = metal
#   normal_tex                    normal map (padrão OpenGL)
#   fator_base, fator_mr, fator_emissao   multiplicadores do material
#   exposicao                     brilho geral da cena

VERTEX = """
#version 130

uniform mat4 p3d_ModelViewProjectionMatrix;
uniform mat4 p3d_ModelViewMatrix;
uniform mat3 p3d_NormalMatrix;

in vec4 p3d_Vertex;
in vec3 p3d_Normal;
in vec2 p3d_MultiTexCoord0;

out vec3 v_position;
out vec3 v_normal;
out vec2 v_uv;

void main() {
    vec4 view_position = p3d_ModelViewMatrix * p3d_Vertex;
    v_position = view_position.xyz;
    v_normal = normalize(p3d_NormalMatrix * p3d_Normal);
    v_uv = p3d_MultiTexCoord0;
    gl_Position = p3d_ModelViewProjectionMatrix * p3d_Vertex;
}
"""


FRAGMENT = """
#version 130

uniform sampler2D basecolor_tex;
uniform sampler2D metallic_tex;
uniform sampler2D roughness_tex;
uniform sampler2D normal_tex;
uniform sampler2D emissive_tex;

uniform vec4 fator_base;
uniform vec2 fator_mr;
uniform vec3 fator_emissao;
uniform vec4 canal_metal;
uniform vec4 canal_rough;
uniform float exposicao;

uniform vec4 p3d_ColorScale;

in vec3 v_position;
in vec3 v_normal;
in vec2 v_uv;

out vec4 fragColor;

const float PI = 3.14159265359;


float DistributionGGX(vec3 N, vec3 H, float roughness) {
    float a = roughness * roughness;
    float a2 = a * a;
    float NdotH = max(dot(N, H), 0.0);
    float d = NdotH * NdotH * (a2 - 1.0) + 1.0;
    return a2 / max(PI * d * d, 0.0001);
}

float GeometrySchlickGGX(float NdotV, float roughness) {
    float r = roughness + 1.0;
    float k = (r * r) / 8.0;
    return NdotV / max(NdotV * (1.0 - k) + k, 0.0001);
}

float GeometrySmith(vec3 N, vec3 V, vec3 L, float roughness) {
    return GeometrySchlickGGX(max(dot(N, V), 0.0), roughness)
         * GeometrySchlickGGX(max(dot(N, L), 0.0), roughness);
}

vec3 FresnelSchlick(float cosTheta, vec3 F0) {
    return F0 + (1.0 - F0) * pow(clamp(1.0 - cosTheta, 0.0, 1.0), 5.0);
}

// Base tangente pelas derivadas de tela ("cotangent frame"):
// funciona sem tangentes no modelo e respeita UVs espelhadas.
vec3 aplicarNormalMap(vec3 N) {
    vec3 dp1 = dFdx(v_position);
    vec3 dp2 = dFdy(v_position);
    vec2 duv1 = dFdx(v_uv);
    vec2 duv2 = dFdy(v_uv);

    vec3 dp2perp = cross(dp2, N);
    vec3 dp1perp = cross(N, dp1);
    vec3 T = dp2perp * duv1.x + dp1perp * duv2.x;
    vec3 B = dp2perp * duv1.y + dp1perp * duv2.y;

    float escala = max(dot(T, T), dot(B, B));
    if (escala < 1e-20) {
        return N;
    }
    float inv = inversesqrt(escala);

    vec3 n = texture(normal_tex, v_uv).rgb * 2.0 - 1.0;
    return normalize(mat3(T * inv, B * inv, N) * n);
}

void main() {
    vec4 baseColor = texture(basecolor_tex, v_uv) * fator_base;
    baseColor.rgb *= p3d_ColorScale.rgb;

    float metallic = clamp(dot(texture(metallic_tex, v_uv), canal_metal) * fator_mr.x, 0.0, 1.0);
    float roughness = clamp(dot(texture(roughness_tex, v_uv), canal_rough) * fator_mr.y, 0.045, 1.0);

    vec3 N = normalize(v_normal);
    if (!gl_FrontFacing) {
        N = -N;
    }
    N = aplicarNormalMap(N);

    vec3 V = normalize(-v_position);
    vec3 L = normalize(vec3(-0.45, 0.65, 0.75));
    vec3 H = normalize(V + L);

    vec3 F0 = mix(vec3(0.04), baseColor.rgb, metallic);
    float NdotL = max(dot(N, L), 0.0);

    vec3 F = FresnelSchlick(max(dot(H, V), 0.0), F0);
    vec3 specular = DistributionGGX(N, H, roughness) * GeometrySmith(N, V, L, roughness) * F
                  / (4.0 * max(dot(N, V), 0.0) * NdotL + 0.0001);

    vec3 kD = (vec3(1.0) - F) * (1.0 - metallic);
    vec3 radiance = vec3(1.5, 1.55, 1.7);

    vec3 cor = baseColor.rgb * vec3(0.22, 0.25, 0.32)
             + (kD * baseColor.rgb / PI + specular) * radiance * NdotL
             + texture(emissive_tex, v_uv).rgb * fator_emissao;

    cor *= exposicao;
    cor = cor / (cor + vec3(1.0));       // tone mapping (Reinhard)
    cor = pow(cor, vec3(1.0 / 2.2));     // gama

    fragColor = vec4(cor, baseColor.a * p3d_ColorScale.a);
}
"""


def criar_shader_pbr() -> Shader:
    return Shader(language=Shader.GLSL, vertex=VERTEX, fragment=FRAGMENT)


# ======================================================================
# PRODUTOS 3D
# ======================================================================
#
# Catálogo e modelos 3D dos produtos.
#
# Formatos aceitos (definidos em config/produtos.json):
#
#   .obj  + 4 texturas (basecolor, metallic, roughness, normal) na
#         subpasta "texturas" do produto. É o formato atual.
#
#   .glb  materiais e texturas embutidos.
#
# Na primeira execução (ou quando o arquivo muda) o modelo é convertido
# para um cache .bam na subpasta "cache" do produto, em um processo
# separado: a janela não trava e a memória usada na conversão é
# devolvida ao terminar. Nas execuções seguintes o cache carrega em
# uma fração de segundo. Pode apagar a pasta "cache" quando quiser:
# ela é recriada.
#
# "rotacao_inicial" ([x, y, z] em graus) corrige a orientação com que o
# modelo foi exportado, para que ele comece de frente para o visitante.
#
# Todo modelo é centralizado e redimensionado para `tamanho_padrao`;
# "escala" no catálogo é só um multiplicador. As posições dos hotspots
# usam esse espaço normalizado, então não dependem das unidades em que
# o modelo foi exportado.

TIPOS_TEXTURA = ("basecolor", "metallic", "roughness", "normal")


# ======================================================================
# VALIDAÇÃO DO CATÁLOGO
# ======================================================================

def _caminho_real(caminho: Path) -> Path:
    """Caminho com a grafia (maiúsculas/minúsculas) que está no disco.

    No Windows, "models/produto1" encontra a pasta "Produto1", mas o
    Panda3D compara a grafia; usar a grafia real evita esse problema.
    """
    return Path(os.path.realpath(caminho))


def validar_catalogo(catalogo: list, base_dir: Path) -> list:

    log = obter_log()
    validos = []

    for indice, item in enumerate(catalogo):

        nome = item.get("id") or f"produto #{indice + 1}"

        if "pasta" not in item or "modelo" not in item:
            log.warning("[IGNORADO] %s: faltam 'pasta' ou 'modelo'.", nome)
            continue

        pasta = base_dir / "models" / item["pasta"]
        modelo = pasta / item["modelo"]

        if not modelo.is_file():
            log.warning("[IGNORADO] %s: modelo não encontrado (%s).", nome, modelo)
            continue

        modelo = _caminho_real(modelo)
        pasta = modelo.parent

        produto = dict(item)
        produto["id"] = nome
        produto["caminho_modelo"] = modelo
        produto.setdefault("escala", 1.0)
        produto.setdefault("hotspots", [])

        if modelo.suffix.lower() in (".glb", ".gltf"):
            produto["formato"] = "gltf"
            validos.append(produto)
            log.info("[OK] %s (glTF).", nome)
            continue

        texturas = item.get("texturas", {})
        caminhos = {}
        faltando = []

        for tipo in TIPOS_TEXTURA:
            caminho = pasta / "texturas" / texturas.get(tipo, "")
            if tipo in texturas and caminho.is_file():
                caminhos[tipo] = _caminho_real(caminho)
            else:
                faltando.append(tipo)

        if faltando:
            log.warning("[IGNORADO] %s: texturas ausentes: %s.", nome, ", ".join(faltando))
            continue

        produto["formato"] = "obj"
        produto["texturas_caminhos"] = caminhos
        validos.append(produto)
        log.info("[OK] %s (OBJ).", nome)

    return validos


# ======================================================================
# TEXTURAS PADRÃO E MATERIAIS
# ======================================================================

def _textura_solida(nome, rgba):
    textura = PandaTexture(nome)
    textura.setup2dTexture(1, 1, PandaTexture.T_unsigned_byte, PandaTexture.F_rgba)
    textura.setRamImageAs(bytes(rgba), "RGBA")
    return textura


_TEX_BRANCA = None
_TEX_PRETA = None
_TEX_NORMAL = None

CANAL_R = LVecBase4f(1, 0, 0, 0)
CANAL_G = LVecBase4f(0, 1, 0, 0)
CANAL_B = LVecBase4f(0, 0, 1, 0)


def _texturas_padrao():
    global _TEX_BRANCA, _TEX_PRETA, _TEX_NORMAL
    if _TEX_BRANCA is None:
        _TEX_BRANCA = _textura_solida("padrao_branca", (255, 255, 255, 255))
        _TEX_PRETA = _textura_solida("padrao_preta", (0, 0, 0, 255))
        _TEX_NORMAL = _textura_solida("padrao_normal", (128, 128, 255, 255))
    return _TEX_BRANCA, _TEX_PRETA, _TEX_NORMAL


def _marcar_srgb(textura):
    # Texturas de cor em sRGB: a GPU converte para linear na leitura.
    if textura.getNumComponents() >= 4:
        textura.setFormat(PandaTexture.F_srgb_alpha)
    else:
        textura.setFormat(PandaTexture.F_srgb)


def _aplicar_materiais_gltf(modelo):
    """Cada geometria recebe as texturas e fatores do seu material."""

    branca, _, normal_plana = _texturas_padrao()

    for no in modelo.findAllMatches("**/+GeomNode"):
        geom_node = no.node()

        for i in range(geom_node.getNumGeoms()):
            estado = geom_node.getGeomState(i)

            por_modo = {}
            atrib_tex = estado.getAttrib(TextureAttrib)
            if atrib_tex is not None:
                for k in range(atrib_tex.getNumOnStages()):
                    estagio = atrib_tex.getOnStage(k)
                    por_modo.setdefault(estagio.getMode(), atrib_tex.getOnTexture(estagio))

            fator_base = LVecBase4f(1, 1, 1, 1)
            metallic, roughness = 1.0, 1.0
            emissao = LVecBase3f(0, 0, 0)

            atrib_mat = estado.getAttrib(MaterialAttrib)
            if atrib_mat is not None and atrib_mat.getMaterial():
                material = atrib_mat.getMaterial()
                if material.hasBaseColor():
                    fator_base = LVecBase4f(material.getBaseColor())
                metallic = material.getMetallic()
                roughness = material.getRoughness()
                if material.hasEmission():
                    emissao = LVecBase4f(material.getEmission()).getXyz()

            mr = por_modo.get(TextureStage.M_selector, branca)

            entradas = {
                "basecolor_tex": por_modo.get(TextureStage.M_modulate, branca),
                "metallic_tex": mr,
                "roughness_tex": mr,
                "normal_tex": por_modo.get(TextureStage.M_normal, normal_plana),
                "emissive_tex": por_modo.get(TextureStage.M_emission, branca),
                "fator_base": fator_base,
                "fator_mr": LVecBase2f(metallic, roughness),
                "fator_emissao": emissao,
                "canal_metal": CANAL_B,
                "canal_rough": CANAL_G,
            }

            atrib = ShaderAttrib.make()
            for nome, valor in entradas.items():
                atrib = atrib.setShaderInput(nome, valor)

            geom_node.setGeomState(i, estado.setAttrib(atrib))


# ======================================================================
# GLB -> CACHE .BAM (processo separado)
# ======================================================================

VERSAO_CACHE = 3   # aumente para invalidar todos os caches existentes


def ler_obj(caminho: Path):
    """Leitor de OBJ próprio, independente da versão do Ursina.

    Segue a mesma convenção do leitor do Ursina (eixo X invertido em
    posições e normais, mesma ordem dos triângulos), então os modelos
    aparecem na mesma orientação de antes. Polígonos com mais de 3 lados
    são divididos em triângulos; sem normais no arquivo, elas são
    calculadas por face.
    """

    import numpy as np
    from panda3d.core import Geom, GeomNode, GeomTriangles, GeomVertexData, GeomVertexFormat

    posicoes, uvs, normais = [], [], []
    idx_v, idx_t, idx_n = [], [], []

    with open(caminho, encoding="utf-8", errors="replace") as arquivo:
        for linha in arquivo:
            if linha.startswith("v "):
                posicoes.append(linha.split()[1:4])
            elif linha.startswith("vt "):
                uvs.append((linha.split()[1:3] + ["0"])[:2])
            elif linha.startswith("vn "):
                normais.append(linha.split()[1:4])
            elif linha.startswith("f "):
                cantos = [c.split("/") for c in linha.split()[1:]]
                for i in range(1, len(cantos) - 1):          # leque de triângulos
                    for canto in (cantos[0], cantos[i], cantos[i + 1]):
                        idx_v.append(int(canto[0]))
                        idx_t.append(int(canto[1]) if len(canto) > 1 and canto[1] else 0)
                        idx_n.append(int(canto[2]) if len(canto) > 2 and canto[2] else 0)

    if not posicoes or not idx_v:
        raise RuntimeError(f"OBJ sem geometria: {caminho}")

    def resolver(indices, total):
        # OBJ começa em 1; índices negativos contam do fim; 0 = ausente.
        indices = np.asarray(indices, dtype=np.int64)
        return np.where(indices > 0, indices - 1, total + indices)

    v = np.asarray(posicoes, dtype=np.float32)
    v[:, 0] *= -1                                             # mesma convenção do Ursina
    cantos_v = v[resolver(idx_v, len(v))]
    n_cantos = len(cantos_v)

    if uvs and any(idx_t):
        t = np.asarray(uvs, dtype=np.float32)
        cantos_t = t[resolver(idx_t, len(t))]
    else:
        cantos_t = np.zeros((n_cantos, 2), dtype=np.float32)

    if normais and all(idx_n):
        n = np.asarray(normais, dtype=np.float32)
        n[:, 0] *= -1
        cantos_n = n[resolver(idx_n, len(n))]
    else:
        tri = cantos_v.reshape(-1, 3, 3)
        face = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        face /= np.maximum(np.linalg.norm(face, axis=1, keepdims=True), 1e-12)
        cantos_n = np.repeat(face, 3, axis=0).astype(np.float32)

    dados = np.ascontiguousarray(np.hstack([cantos_v, cantos_n, cantos_t]), dtype=np.float32)

    vdata = GeomVertexData("obj", GeomVertexFormat.getV3n3t2(), Geom.UH_static)
    vdata.uncleanSetNumRows(n_cantos)
    memoryview(vdata.modifyArray(0)).cast("B")[:] = dados.tobytes()

    triangulos = GeomTriangles(Geom.UH_static)
    triangulos.setIndexType(Geom.NT_uint32)
    triangulos.addConsecutiveVertices(0, n_cantos)
    triangulos.closePrimitive()

    geom = Geom(vdata)
    geom.addPrimitive(triangulos)
    no = GeomNode(caminho.stem)
    no.addGeom(geom)
    return NodePath(no)


def converter_modelo(origem: str, destino: str):
    """Executado no processo separado (main.py --converter-modelo).

    Lê o .obj ou .glb e grava a geometria em .bam (formato nativo do
    Panda3D, que carrega em uma fração de segundo).
    """

    from panda3d.core import loadPrcFileData
    # Mesmo sistema de coordenadas do Ursina (y para cima).
    loadPrcFileData("", "window-type none\naudio-library-name null\n"
                        "coordinate-system y-up-left\nvfs-case-sensitive false")

    caminho = Path(origem)

    if caminho.suffix.lower() == ".obj":
        modelo = ler_obj(caminho)
    else:
        import gltf
        modelo = NodePath(gltf.load_model(str(caminho)))

    if not modelo.writeBamFile(Filename.fromOsSpecific(destino)):
        raise RuntimeError(f"Não foi possível gravar {destino}")


def _caminho_cache(origem: Path) -> Path:
    return origem.parent / "cache" / f"{origem.name}.v{VERSAO_CACHE}.bam"


def _carregar_modelo(produto, script_principal: Path, aguardar=None):
    """Carrega a geometria do produto usando o cache .bam.

    Primeira vez (ou modelo alterado): converte em um processo separado.
    A janela continua respondendo enquanto isso, porque `aguardar` é
    chamado periodicamente para redesenhar a tela de carregamento.
    """

    log = obter_log()
    origem = produto["caminho_modelo"]
    cache = _caminho_cache(origem)

    if not (cache.is_file() and cache.stat().st_mtime >= origem.stat().st_mtime):

        cache.parent.mkdir(exist_ok=True)
        temporario = cache.with_name(cache.name + ".tmp")
        for sobra in (temporario, temporario.with_name(temporario.name + ".pz")):
            sobra.unlink(missing_ok=True)

        log.info("Preparando %s (só na primeira vez; pode levar alguns minutos)...", origem.name)
        inicio = time.time()

        registro_erro = cache.with_name(cache.name + ".erro.txt")

        with open(registro_erro, "w", encoding="utf-8", errors="replace") as saida_erro:
            processo = subprocess.Popen([
                sys.executable, str(script_principal),
                "--converter-modelo", str(origem), str(temporario),
            ], stderr=saida_erro)

            while processo.poll() is None:
                if aguardar is not None:
                    aguardar(time.time() - inicio)
                time.sleep(0.05)

        if processo.returncode != 0 or not temporario.is_file():
            for sobra in (temporario, temporario.with_name(temporario.name + ".pz")):
                sobra.unlink(missing_ok=True)
            detalhe = registro_erro.read_text(encoding="utf-8", errors="replace").strip()
            ultima = detalhe.splitlines()[-1] if detalhe else ""
            if ultima:
                motivo = ultima
            elif processo.returncode in (-9, 3221225477, -1073741819, 3221226505):
                motivo = "o processo foi encerrado pelo sistema (provável falta de memória)"
            else:
                motivo = f"código de saída {processo.returncode}"
            log.error("Falha ao preparar %s: %s", origem.name, motivo)
            if detalhe:
                log.error("Detalhes do erro:\n%s", detalhe[-3000:])
            if "memória" in motivo or "MemoryError" in detalhe:
                log.error("Modelo grande demais: reduza o número de faces (Decimate).")
            return None

        registro_erro.unlink(missing_ok=True)
        temporario.replace(cache)
        log.info("%s preparado em %.1fs (cache: %s).", origem.name, time.time() - inicio, cache.name)

    inicio = time.time()
    no = PandaLoader.getGlobalPtr().loadSync(Filename.fromOsSpecific(str(cache)))

    if no is None:
        log.error("Cache ilegível, será recriado na próxima execução: %s", cache)
        cache.unlink(missing_ok=True)
        return None

    log.info("%s carregado do cache em %.1fs.", origem.name, time.time() - inicio)
    return NodePath(no)


# ======================================================================
# PRODUTO 3D
# ======================================================================

def _normalizar(modelo, referencia, tamanho):
    """Centraliza na origem e ajusta a maior dimensão para `tamanho`."""

    limites = modelo.getTightBounds(referencia)
    if not limites:
        return

    minimo, maximo = limites
    dimensoes = maximo - minimo
    maior = max(dimensoes.x, dimensoes.y, dimensoes.z)
    if maior <= 1e-9:
        return

    modelo.setScale(modelo.getScale() * (tamanho / maior))

    minimo, maximo = modelo.getTightBounds(referencia)
    modelo.setPos(modelo.getPos() - (minimo + maximo) * 0.5)


class Produto3D:
    """Um produto carregado: entidade 3D + dados do catálogo."""

    def __init__(self, dados, entidade, modelo):
        self.dados = dados
        self.entidade = entidade
        self.modelo = modelo
        self.hotspots = []   # preenchido pelo gerenciador de hotspots

    @property
    def id(self):
        return self.dados["id"]

    @property
    def escala(self):
        return float(self.dados.get("escala", 1.0))

    def mostrar(self, visivel: bool):
        self.entidade.enabled = visivel

    def definir_alpha(self, alpha):
        self.entidade.setColorScale(1, 1, 1, alpha)
        if alpha < 0.999:
            self.entidade.setTransparency(TransparencyAttrib.M_alpha)
        else:
            self.entidade.clearTransparency()

    def restaurar(self):
        self.entidade.scale = self.escala
        self.entidade.rotation = (0, 0, 0)
        self.entidade.position = (0, 0, 0)
        self.definir_alpha(1.0)

    # --- animações de entrada e saída ---------------------------------

    # Sem transparência: em malhas complexas, um modelo semitransparente
    # mostra as faces internas ("raio X"). A troca usa só escala/movimento.

    def animar_saida(self, p):
        self.entidade.scale = self.escala * max(1.0 - ease_in_cubic(p), 0.01)
        self.entidade.rotation_y = 60 * ease_in_cubic(p)

    def animar_entrada(self, p):

        tipo = self.dados.get("animacao_entrada", "giro")
        e = self.entidade

        if tipo == "giro":
            e.scale = self.escala * max(ease_out_back(p), 0.01)
            e.rotation_y = -140 * (1 - ease_out_cubic(p))

        elif tipo == "subida":
            e.scale = self.escala * max(ease_out_cubic(p), 0.01)
            e.y = -1.6 * (1 - ease_out_cubic(p))

        elif tipo == "escala":
            e.scale = self.escala * max(ease_out_back(p), 0.01)

        else:
            e.scale = self.escala


def criar_produto(dados, pivot, shader, cfg_cena, script_principal, aguardar=None) -> Produto3D:

    branca, preta, _ = _texturas_padrao()

    modelo = _carregar_modelo(dados, script_principal, aguardar)
    if modelo is None:
        return None

    entidade = Entity(parent=pivot, shader=shader)
    modelo.reparentTo(entidade)

    # Corrige a orientação de exportação (ex.: [0, 180, 0] se o produto
    # aparecer de costas). Mesma convenção de rotation_x/y/z do Ursina.
    rx, ry, rz = (list(dados.get("rotacao_inicial", [0, 0, 0])) + [0, 0, 0])[:3]
    modelo.setHpr(-ry, -rx, rz)

    if dados["formato"] == "gltf":
        _aplicar_materiais_gltf(modelo)

    else:
        for tipo, caminho in dados["texturas_caminhos"].items():
            try:
                textura = Texture(caminho)
            except Exception as erro:
                raise RuntimeError(f"Textura não carregou: {caminho} ({erro})")
            if tipo == "basecolor":
                _marcar_srgb(textura._texture)
            entidade.set_shader_input(f"{tipo}_tex", textura)

        entidade.set_shader_input("emissive_tex", preta)
        entidade.set_shader_input("fator_base", LVecBase4f(1, 1, 1, 1))
        entidade.set_shader_input("fator_mr", LVecBase2f(1, 1))
        entidade.set_shader_input("fator_emissao", LVecBase3f(0, 0, 0))
        entidade.set_shader_input("canal_metal", CANAL_R)
        entidade.set_shader_input("canal_rough", CANAL_R)

    entidade.set_shader_input("exposicao", float(cfg_cena["exposicao"]))

    _normalizar(modelo, entidade, float(cfg_cena["tamanho_padrao"]))

    produto = Produto3D(dados, entidade, modelo)
    produto.restaurar()

    return produto