<div align="center">

# 🧹 arrumei

**Organize pastas bagunçadas (como Downloads) em segundos, com simulação, desfazer e detecção de duplicatas.**

[![CI](https://github.com/martinovskidaniel04-dotcom/Arrumei/actions/workflows/ci.yml/badge.svg)](https://github.com/martinovskidaniel04-dotcom/Arrumei/actions/workflows/ci.yml)
[![Licença: MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![mypy: strict](https://img.shields.io/badge/mypy-strict-2a6db2.svg)](https://mypy-lang.org/)

**Português** · [English](README.en.md)

<img src="docs/demo.gif" alt="Demonstração do arrumei: simulação, organização e desfazer" width="760">

</div>

---

O `arrumei` pega uma pasta caótica e move cada arquivo para uma subpasta por
categoria (**Imagens, Documentos, Vídeos, Áudio, Compactados, Código, Outros**),
opcionalmente separando por **ano/mês**. Ele foi feito para ser **seguro por padrão**:
só simula até você pedir `--apply`, nunca sobrescreve nada e qualquer execução
pode ser desfeita com `arrumei undo`.

## ✨ Destaques

- 🔍 **Simulação por padrão.** Você vê exatamente o que vai acontecer antes de qualquer mudança.
- ↩️ **Desfazer.** Cada execução grava um log JSON; `arrumei undo` restaura tudo (e funciona várias vezes, voltando no histórico).
- 🧬 **Duplicatas por SHA-256.** Encontra cópias idênticas, mesmo com nomes diferentes, e pode separá-las em `_Duplicados`.
- 🛡️ **Não estraga nada.** Não sobrescreve, não sai da pasta alvo, não segue links e ignora arquivos ocultos, de sistema e em uso.
- 🗓️ **Por data.** `--by-date` cria `Imagens/2024/03/...` a partir da data de modificação.
- ⚙️ **Regras em YAML.** Crie categorias, mude extensões e ignore padrões glob.
- 💻 **Multiplataforma.** Linux, macOS e Windows, testado no CI com Python 3.10 a 3.14.
- 📦 **Leve.** Só a biblioteca padrão e o PyYAML.

## 📦 Instalação

Requer **Python 3.10+**.

```bash
# Recomendado para ferramentas de terminal: pipx (ambiente isolado)
pipx install git+https://github.com/martinovskidaniel04-dotcom/Arrumei.git

# Ou com pip
pip install git+https://github.com/martinovskidaniel04-dotcom/Arrumei.git

# Ou a partir do código-fonte
git clone https://github.com/martinovskidaniel04-dotcom/Arrumei.git
cd Arrumei
pip install .
```

Depois: `arrumei --version` (ou `python -m arrumei --version`).

## 🚀 Uso rápido

```bash
arrumei ~/Downloads                     # 1. veja o plano (nada é movido)
arrumei ~/Downloads --apply             # 2. organize de verdade
arrumei undo ~/Downloads                # 3. mudou de ideia? desfaça
```

No Windows (PowerShell): `arrumei "$env:USERPROFILE\Downloads"`.

### Antes e depois

```text
Downloads/                              Downloads/
├── IMG_2041.jpg                        ├── Imagens/IMG_2041.jpg
├── IMG_2041 (1).jpg   ← cópia idêntica ├── Documentos/contrato-aluguel.pdf
├── contrato-aluguel.pdf                ├── Vídeos/aula-01.mp4
├── aula-01.mp4                         ├── Áudio/podcast-ep12.mp3
├── podcast-ep12.mp3                    ├── Compactados/fotos-viagem.zip
├── fotos-viagem.zip                    ├── Outros/instalador.exe
├── instalador.exe                      ├── _Duplicados/IMG_2041 (1).jpg
├── filme.mkv.part     ← baixando       ├── filme.mkv.part   ← intocado
└── .DS_Store          ← sistema        ├── .DS_Store        ← intocado
                                        └── .arrumei/history/<id>.json  ← log do undo
```

*(resultado de `arrumei ~/Downloads --apply --move-duplicates`)*

## 🧰 Comandos e opções

| Comando | Descrição |
| --- | --- |
| `arrumei PASTA [opções]` | Organiza a pasta (atalho para `arrumei organize PASTA`). |
| `arrumei undo PASTA [--dry-run]` | Desfaz a última execução ainda não desfeita. |
| `arrumei config [-o ARQUIVO]` | Mostra (ou salva em UTF-8) as regras padrão em YAML. |

| Opção | O que faz |
| --- | --- |
| `--dry-run` | **Padrão.** Mostra o plano sem mover nada. |
| `--apply` | Executa as movimentações. |
| `--by-date` | Subpastas por ano/mês de modificação: `Imagens/2024/03/foto.jpg`. |
| `-r`, `--recursive` | Inclui arquivos das subpastas (achata a estrutura). Pastas de categoria já existentes não são reorganizadas. |
| `-i`, `--ignore PADRÃO` | Padrão glob a ignorar (repetível). Compara com o nome e o caminho relativo, sem diferenciar maiúsculas. Ex.: `--ignore "*.iso" --ignore "projetos/"`. |
| `-d`, `--move-duplicates` | Move cópias idênticas (mesmo SHA-256) para `_Duplicados`. |
| `-c`, `--config ARQUIVO` | Usa regras de um arquivo YAML. |
| `-v`, `--verbose` | Mostra detalhes: arquivos ignorados e o motivo, tamanhos, regras usadas. |
| `--no-color` | Desativa cores (o padrão [`NO_COLOR`](https://no-color.org) também é respeitado). |

### Mais exemplos

```bash
# Fotos e documentos separados por ano/mês
arrumei ~/Downloads --by-date --apply

# Organizar também as subpastas, ignorando ISOs e a pasta "projetos"
arrumei ~/Downloads -r --ignore "*.iso" --ignore "projetos/" --apply

# Separar duplicatas para revisar depois (nada é apagado)
arrumei ~/Downloads --move-duplicates --apply

# Prévia do undo, depois o undo de verdade
arrumei undo ~/Downloads --dry-run
arrumei undo ~/Downloads

# Ver tudo que foi ignorado e por quê
arrumei ~/Downloads -v
```

**Códigos de saída:** `0` sucesso · `1` erro ou alguma falha ao mover · `2` uso incorreto · `130` interrompido (Ctrl+C).

## ⚙️ Configuração (YAML)

As regras padrão vêm embutidas. Para personalizar:

```bash
arrumei config -o minhas-regras.yaml          # exporta as regras padrão
arrumei ~/Downloads --config minhas-regras.yaml
```

Se existir um arquivo **`.arrumei.yaml` dentro da pasta alvo**, ele é usado
automaticamente. Ordem de prioridade: `--config` → `.arrumei.yaml` na pasta → padrão embutido.

```yaml
# minhas-regras.yaml
extend_defaults: true        # mescla com as regras padrão (false = só as suas)

fallback: Outros             # destino de extensões desconhecidas
duplicates_folder: _Duplicados

ignore:                      # padrões glob nunca movidos
  - "*.torrent"
  - "trabalho/*"

categories:
  Planilhas: [xlsx, xls, ods, csv]   # nova categoria; "csv" sai de Documentos
  Instaladores: [exe, msi, dmg, deb, rpm, appimage]
  Código: []                         # desativa: .py, .js... vão para "Outros"
```

Regras de mesclagem com `extend_defaults: true`:

- A lista de uma categoria **substitui** a lista padrão dessa categoria.
- Uma extensão listada passa a pertencer **só** à categoria onde você a colocou.
- Extensões compostas funcionam: `tar.gz` tem prioridade sobre `gz`.
- Nomes de categoria são validados (sem `/`, `..`, nomes reservados do Windows etc.).

<details>
<summary><b>Categorias padrão</b></summary>

| Categoria | Extensões (resumo) |
| --- | --- |
| Imagens | jpg, jpeg, png, gif, webp, heic, svg, raw, psd… |
| Documentos | pdf, doc(x), odt, txt, md, xls(x), csv, ppt(x), epub… |
| Vídeos | mp4, mkv, avi, mov, webm, m4v… |
| Áudio | mp3, wav, flac, aac, ogg, m4a, opus… |
| Compactados | zip, rar, 7z, tar, gz, tar.gz, iso, dmg… |
| Código | py, js, ts, java, c, cpp, go, rs, html, css, json, yaml, sql… |
| Outros | todo o resto |

Lista completa: `arrumei config`.

</details>

## 🛡️ Garantias de segurança

- **Nunca sobrescreve.** O nome de destino é reservado de forma atômica; em conflito vira `nome (1).ext`, `nome (2).ext`... (sem diferenciar maiúsculas, seguro em Windows/macOS).
- **Nunca sai da pasta alvo.** Links simbólicos e junções não são seguidos nem movidos, e todo destino é verificado depois de resolver o caminho.
- **Não toca em:** arquivos ocultos (`.algo`, atributo oculto do Windows, flag do macOS), arquivos de sistema (`desktop.ini`, `Thumbs.db`, `.DS_Store`...), downloads incompletos (`.part`, `.crdownload`, `.download`...), arquivos de lock do Office e arquivos **abertos por outros programas** (Linux via `/proc`; Windows por bloqueio de arquivo).
- **Reconfere antes de mover.** Se um arquivo mudou entre a análise e a execução, ele é pulado.
- **Pastas protegidas.** Recusa organizar a raiz do sistema ou a pasta pessoal inteira.
- **Undo confiável.** O log é gravado de forma atômica, inclusive se você interromper com Ctrl+C.
- **Duplicatas nunca são apagadas.** Elas só são separadas para você revisar.

### Como as duplicatas são detectadas

1. Arquivos são agrupados por tamanho; só quem tem tamanho igual é lido (rápido mesmo em pastas grandes).
2. O SHA-256 confirma o conteúdo idêntico.
3. Fica no lugar o arquivo **já organizado** (ex.: `Imagens/foto.jpg` de uma execução anterior); se não houver, o **mais antigo**. As demais cópias são as duplicatas.
4. Arquivos vazios são ignorados.

## 🗺️ Roadmap

- [ ] Publicar no PyPI (`pip install arrumei`)
- [ ] Mensagens em inglês (i18n)
- [ ] Modo `watch`: organizar automaticamente quando chega um arquivo novo
- [ ] Regras por nome, tamanho e idade (ex.: `fatura*.pdf` → `Finanças`)
- [ ] Detecção de arquivos em uso no macOS
- [ ] `arrumei history` para listar execuções anteriores
- [ ] Barra de progresso para pastas muito grandes
- [ ] Opção de enviar duplicatas para a lixeira do sistema

## 🤝 Contribuindo

Contribuições são bem-vindas! Veja o [CONTRIBUTING.md](CONTRIBUTING.md) para montar o
ambiente, rodar testes/lint e o padrão de commits. Mudanças notáveis ficam no
[CHANGELOG.md](CHANGELOG.md).

## 📄 Licença

[MIT](LICENSE)
