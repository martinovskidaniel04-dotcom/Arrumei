# Contribuindo com o arrumei

Obrigado pelo interesse! Este guia explica como preparar o ambiente, rodar as
verificações e enviar mudanças. *(English summary at the end.)*

## Ambiente de desenvolvimento

Requer Python 3.10 ou mais recente.

```bash
git clone https://github.com/martinovskidaniel04-dotcom/Arrumei.git
cd Arrumei
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

## Verificações (as mesmas do CI)

```bash
pytest --cov=arrumei --cov-report=term-missing --cov-fail-under=85   # testes + cobertura
ruff check .                # lint
ruff format --check .       # formatação (use `ruff format .` para corrigir)
mypy                        # tipagem estrita
```

O CI roda os testes em **Linux, macOS e Windows** (Python 3.10 a 3.14), além de
lint, tipagem e um teste do pacote instalado a partir da wheel. Um pull request só
entra com tudo verde.

## Regra de ouro: segurança dos arquivos

O `arrumei` mexe em arquivos reais, então:

- **Testes sempre usam pastas temporárias** (`tmp_path` do pytest, via a fixture
  `root`). Nunca aponte testes para pastas reais.
- Durante o desenvolvimento, experimente `--apply` **apenas em pastas
  descartáveis** criadas para isso.
- Toda movimentação deve passar por `fileops.safe_move` (nunca sobrescreve) e todo
  destino por `fileops.ensure_within` (nunca sai da pasta alvo).
- Não inclua segredos, caminhos pessoais ou dados reais em código, testes ou docs.

## Estrutura do código

```text
src/arrumei/
├── cli.py          # argparse e orquestração dos comandos
├── config.py       # regras (YAML + padrão embutido em defaults.yaml)
├── safety.py       # ocultos, sistema, links, arquivos em uso, pastas protegidas
├── scanner.py      # varredura segura da pasta
├── planner.py      # plano: categorias, por data, conflitos, duplicatas
├── hashing.py      # SHA-256 em blocos
├── fileops.py      # mover sem sobrescrever, criar/remover pastas com segurança
├── executor.py     # aplica o plano e grava o log
├── journal.py      # log JSON das execuções (.arrumei/history)
├── undo.py         # desfaz a última execução
├── console.py      # saída colorida
└── report.py       # listagens e resumo
```

## Estilo

- Código, nomes e docstrings em **inglês** (padrão Google); mensagens para o
  usuário em **português**.
- Tipagem completa (`mypy --strict`) e funções pequenas, com uma responsabilidade.
- Toda mudança de comportamento vem com teste. Cubra também os casos de erro.

## Commits e pull requests

Usamos [Conventional Commits](https://www.conventionalcommits.org/pt-br/):

```text
feat(planner): suporta regras por tamanho de arquivo
fix(undo): restaura arquivos com nomes Unicode no macOS
docs: explica a opção --ignore
test(scanner): cobre links simbólicos quebrados
```

Tipos comuns: `feat`, `fix`, `docs`, `test`, `refactor`, `perf`, `ci`, `build`, `chore`.

Checklist do PR:

- [ ] Testes novos ou atualizados, e `pytest` passando com cobertura ≥ 85%
- [ ] `ruff check`, `ruff format --check` e `mypy` sem erros
- [ ] `CHANGELOG.md` atualizado na seção *Não lançado*
- [ ] Documentação (README PT/EN) atualizada, se a mudança for visível ao usuário

## Reportando bugs

Abra uma *issue* com: sistema operacional, versão do Python, `arrumei --version`,
o comando usado e a saída com `--verbose` (troque caminhos pessoais por genéricos).

---

## English summary

- Setup: `pip install -e ".[dev]"` inside a virtualenv (Python 3.10+).
- Checks: `pytest --cov=arrumei --cov-fail-under=85`, `ruff check .`,
  `ruff format --check .`, `mypy`. CI runs them on Linux, macOS and Windows.
- Tests must only touch temporary folders (`tmp_path`). Never try `--apply` on
  real folders while developing.
- Code and docstrings in English; user-facing messages in Portuguese.
- Use Conventional Commits and update `CHANGELOG.md`.
