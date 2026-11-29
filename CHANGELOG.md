# Changelog

Todas as mudanças notáveis deste projeto são documentadas aqui.

O formato segue o [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e o
projeto adota o [Versionamento Semântico](https://semver.org/lang/pt-BR/).

## [Não lançado]

## [0.1.0] - 2026-11-29

Primeira versão.

### Adicionado

- Organização por categoria: Imagens, Documentos, Vídeos, Áudio, Compactados,
  Código e Outros, com prioridade para extensões compostas (`tar.gz`).
- Modo simulação (`--dry-run`) como padrão e `--apply` para executar.
- `--by-date` para subpastas por ano/mês de modificação.
- `--recursive` e `--ignore` (padrões glob, repetível).
- Detecção de duplicatas por SHA-256 (só lê arquivos de tamanho igual) e
  `--move-duplicates` para separá-las em `_Duplicados`.
- Tratamento de conflitos sem sobrescrever (`nome (1).ext`), insensível a
  maiúsculas.
- Comando `undo` baseado em log JSON (`.arrumei/history/`), com várias etapas
  de histórico e `--dry-run`.
- Regras em YAML: padrão embutido, `--config`, `.arrumei.yaml` na pasta alvo,
  mesclagem com `extend_defaults` e o comando `arrumei config [-o ARQUIVO]`.
- Proteções: ignora arquivos ocultos, de sistema, links, downloads incompletos e
  arquivos em uso; nunca sai da pasta alvo; recusa a raiz do sistema e a pasta
  pessoal.
- Saída colorida (respeita `NO_COLOR`/`FORCE_COLOR`) com resumo final.
- CI no GitHub Actions: testes em Linux, macOS e Windows (Python 3.10 a 3.14),
  ruff, mypy estrito e verificação da wheel.

[Não lançado]: https://github.com/martinovskidaniel04-dotcom/Arrumei/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/martinovskidaniel04-dotcom/Arrumei/releases/tag/v0.1.0
