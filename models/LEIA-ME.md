# Pasta dos modelos 3D

Cada produto fica em uma subpasta, cadastrada em `config/produtos.json`:

```
models/
  exemplo/            produto de demonstração (vem com o projeto)
    gabinete.obj
    texturas/basecolor.jpg, metallic.jpg, roughness.jpg, normal.jpg
  meu_produto/        seus modelos (.obj com texturas, ou .glb)
```

Somente a pasta `exemplo/` vai para o GitHub. As outras ficam só no seu
computador (veja o `.gitignore`). A subpasta `cache/` de cada produto é
criada automaticamente na primeira execução e pode ser apagada.
