# Apresentação Interativa de Produtos 3D por Gestos
 
Apresentação de produtos 3D controlada pela mão do visitante, via webcam,
para feiras, estandes e showrooms.
 
## Testar em 1 minuto
 
```
git clone https://github.com/Carlos-coder-py/Apresentacao-interativa-de-produtos-em-3D.git
cd Apresentacao-interativa-de-produtos-em-3D
pip install -r requirements.txt
python main.py
```
 
O projeto já vem com um **produto de demonstração** (um gabinete
industrial simples, em `models/exemplo/`) com três hotspots e QR Code.
Mostre a mão aberta para a webcam e gire o produto. Sem webcam, use
`python main.py --simular-mao` (o mouse vira a mão).
 
Também dá para baixar pelo botão **Code → Download ZIP** no GitHub.
 
## Estrutura do projeto
 
Fluxo: `main.py` lê a configuração e abre a janela; `app.py` cria todas
as peças e, a cada quadro, lê a câmera → escolhe a mão → interpreta o
gesto → move o produto → atualiza hotspots, tutorial e debug.
 
Dependências entre os módulos (sem ciclos):
`config` ← `camera`, `maos`, `produtos` ← `interface` ← `hotspots`, `operacao` ← `app`
 
```
main.py                    ponto de entrada
iniciar_quiosque.bat       modo quiosque com reinício automático (Windows)
requirements.txt
config/
  config.json              parâmetros (câmera, gestos, tempos, quiosque...)
  produtos.json            catálogo: textos por idioma, hotspots, QR Code
  textos.json              textos da interface por idioma
assets/
  fontes/marca.ttf         fonte da marca (opcional)
  modelos/                 modelo do MediaPipe (só se precisar da API nova)
models/
  exemplo/gabinete.obj     produto de demonstração
  exemplo/texturas/...     basecolor, metallic, roughness, normal
  <seu produto>/...        seus modelos (ficam fora do Git)
logo_empresa.png           sua logo (opcional, fica fora do Git)
logs/apresentacao.log      log com rotação automática (criado pelo app)
apresentacao/              código
  app.py                   controlador: modos, gestos, troca de produto, teclas
  config.py                leitura da configuração, idiomas e log
  camera.py                webcam + detecção (thread), fundo desfocado
  maos.py                  gestos, filtro One Euro, trava em uma pessoa,
                           poses de referência e mão simulada pelo mouse
  produtos.py              catálogo, carregamento OBJ/GLB, shader PBR, animações
  interface.py             painéis, logo, painel do produto, navegação,
                           barra do punho, QR Code, esqueleto, tutorial
  hotspots.py              pontos de interesse e cards
  operacao.py              painel de debug (F3/F4) e modo quiosque
```
 
## Instalação
 
Testado com Ursina 7.0.0 e 8.3.0 (Python 3.11+).
 
```
pip install -r requirements.txt
python main.py
```
 
O projeto já abre com o produto exemplo. Para usar os seus produtos:
 
1. Coloque o modelo em `models/<pasta do produto>/` (um `.obj` com as
   texturas, ou um `.glb`).
2. Cadastre o produto em `config/produtos.json` (veja "Catálogo" abaixo).
   O jeito mais fácil é copiar o bloco do produto exemplo e trocar
   `id`, `pasta`, `modelo`, textos e hotspots. O bloco do exemplo pode
   ser apagado ou mantido.
3. Opcional: a logo em `logo_empresa.png` e a fonte da marca em
   `assets/fontes/marca.ttf`.
 
Os parâmetros da apresentação (câmera, gestos, tempos, tamanho do
produto, logo, quiosque...) ficam em `config/config.json`.
 
Seus modelos 3D, logo, fonte, caches e logs não vão para o GitHub: o
`.gitignore` envia só o produto exemplo.
 
## Gestos do visitante
 
| Gesto | Ação |
|---|---|
| Mão aberta, movendo | Gira (horizontal) e inclina (vertical) |
| Pinça polegar-indicador | Zoom |
| Apontar com o indicador | Cursor; segure sobre um ponto amarelo para abrir o card |
| Punho fechado (segurar) | Próximo produto |
 
Só uma pessoa controla por vez: o sistema trava na mão mais próxima e
central e a segue. Quem passa atrás não rouba o controle.
 
## Teclas do operador
 
| Tecla | Ação |
|---|---|
| F3 | Painel de debug (FPS, câmera, detecção, gesto, mãos) |
| F4 ou M | Liga/desliga a marcação de hotspots (faixa amarela embaixo) |
| L | Troca o idioma |
| ← → | Produto anterior / próximo |
| F11 | Liga/desliga a tela cheia (fora do modo quiosque) |
| Esc | Sai da tela cheia |
| Ctrl + Shift + Q | Sair |
 
## Modos
 
- **Interativo**: há um visitante controlando.
- **Espera**: ninguém interagindo. Rotação automática e, depois de
  `tempos.tutorial_apos` segundos, o tutorial animado.
- **Atrator**: depois de `tempos.atrator_apos` segundos sem ninguém, faz
  um tour pelos hotspots de cada produto, troca de produto e alterna o
  idioma. Basta levantar a mão para voltar ao modo interativo, no
  idioma padrão.
 
## Catálogo (config/produtos.json)
 
O arquivo é uma lista `[ ... ]` com um bloco `{ ... }` por produto,
separados por vírgula:
 
```json
{
  "id": "produto1",
  "pasta": "produto1",
  "modelo": "modelo.obj",
  "texturas": { "basecolor": "...", "metallic": "...", "roughness": "...", "normal": "..." },
  "escala": 1.0,
  "rotacao_inicial": [0, 180, 0],
  "animacao_entrada": "subida",
  "nome":      { "pt": "...", "en": "...", "es": "..." },
  "descricao": { "pt": "...", "en": "...", "es": "..." },
  "qrcode": "https://..."  (ou um por idioma: { "pt": "...", "en": "..." }),
  "hotspots": [
    { "posicao": [x, y, z], "titulo": { "pt": "..." }, "texto": { "pt": "..." } }
  ]
}
```
 
- Todo texto pode ser uma string simples ou um dicionário por idioma.
  Um idioma ausente usa o idioma padrão.
- `animacao_entrada`: `giro`, `subida`, `escala` ou `nenhuma`.
- `escala`: multiplicador. O modelo já é centralizado e ajustado
  automaticamente (`cena.tamanho_padrao` em `config.json`).
- Posições dos hotspots: escritas para um produto de tamanho 2.5 e
  convertidas automaticamente para o `tamanho_padrao` em uso (o F4 já
  grava nesse padrão). Mudar o tamanho não exige mexer nelas.
- `rotacao_inicial`: `[x, y, z]` em graus, para corrigir a orientação de
  exportação. Use `[0, 180, 0]` se o produto aparecer de costas.
- `qrcode`: página do produto ou formulário de lead. Deixe `""` para
  não mostrar.
- Também aceita `.glb` em `modelo`, sem `texturas` (instale `panda3d-gltf`).
 
### Como posicionar os hotspots
 
1. Rode `python main.py`, mostre o produto e pressione **F4** (ou **M**).
   Aparece uma faixa amarela na parte de baixo da tela e o produto para
   de girar.
2. Clique com o mouse no ponto desejado do produto.
3. A posição aparece no log e é copiada para a área de transferência,
   já no formato `{"posicao": [x, y, z]}`. Cole em `produtos.json`.
 
Se trocar o modelo de um produto ou a sua `rotacao_inicial`, refaça a
marcação com o F4.
 
## Logo
 
Arquivo definido em `interface.logo` (padrão `logo_empresa.png`, de
preferência PNG com fundo transparente). Ajustes em `config.json`, seção
`interface`:
 
- `logo_altura`: altura na tela (padrão `0.1`; a tela tem altura 1).
- `logo_largura_max`: limite para logos muito largas (padrão `0.42`).
- `logo_fundo`: `"auto"` coloca um cartão claro atrás de logos escuras;
  `true` sempre, `false` nunca.
 
## Fonte da marca
 
Coloque o arquivo `.ttf` ou `.otf` em `assets/fontes/marca.ttf`, ou mude
`interface.fonte`. Sem o arquivo, a fonte padrão é usada.
 
## Modo quiosque
 
- `"quiosque": { "ativo": true }` em config.json, ou `python main.py --quiosque`.
- Tela cheia sem bordas, sem cursor, tela sempre ligada. Sair: Ctrl + Shift + Q.
- `iniciar_quiosque.bat` reinicia a apresentação se ela fechar por erro.
- Para iniciar com o Windows: Win + R → `shell:startup` → coloque ali
  um atalho para `iniciar_quiosque.bat`.
 
## Testar sem webcam
 
`python main.py --simular-mao`: o mouse vira a mão.
Mover = girar. Botão direito = pinça. Espaço = apontar. Botão esquerdo = punho.
 
## MediaPipe
 
O código usa a API clássica (`mp.solutions`) quando ela existe. As
versões recentes do MediaPipe removeram essa API. Nesse caso, o código
passa sozinho para a API nova, que precisa do arquivo do modelo:
 
https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task
 
salvo em `assets/modelos/hand_landmarker.task`.
 
Com tudo funcionando, rode `pip freeze > requirements-travado.txt` e use
esse arquivo para instalar as mesmas versões na máquina da feira.
 
## Ajustes finos (config.json)
 
- `filtro.min_cutoff` / `filtro.beta`: suavidade × resposta da mão.
- `gestos.*_sens`: sensibilidade de rotação e zoom.
- `gestos.punho_fator`: aumente se o punho for difícil de reconhecer.
- `trava_mao.tamanho_minimo_palma`: aumente para ignorar pessoas mais
  distantes da câmera.
- `fundo.desfoque` / `fundo.escurecer`: intensidade do desfoque do fundo.
- `cena.exposicao`: brilho geral do produto.
 
## Carregamento e cache dos modelos
 
Na primeira execução (ou quando um `.obj`/`.glb` é alterado), cada modelo
é convertido para um cache `.bam` na subpasta `cache/` do produto. A
conversão roda em um processo separado: a janela continua respondendo e
mostra o progresso. Nas execuções seguintes o cache carrega em uma fração
de segundo. A pasta `cache/` pode ser apagada a qualquer momento: ela é
recriada.
 
## Tamanho dos modelos
 
Para uma tela de feira, 300 a 500 mil triângulos por produto são
suficientes. Modelos muito maiores (milhões de triângulos, OBJ de
centenas de MB) deixam a primeira conversão lenta e podem esgotar a
memória. No Blender: Edit Mode → selecionar tudo → Mesh → Clean Up →
Merge by Distance; depois o modificador Decimate.
 
## Licença do produto de demonstração

O modelo e as texturas de `models/exemplo/` foram gerados por código para
este projeto e podem ser usados livremente.
O modelo e as texturas de `models/exemplo/` foram gerados por código para
este projeto e podem ser usados livremente.
 
