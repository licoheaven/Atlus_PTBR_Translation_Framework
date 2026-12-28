# Atlus PT-BR Framework

Framework reutilizável para projetos de tradução/localização PT-BR de jogos Atlus (PS4/PS5), com ferramentas validadas, scripts de build e patches por jogo.

## Estrutura

```text
Atlus_PTBR_Framework/
├── core/
│   ├── tools/                      # Ferramentas oficiais/validadas (binários)
│   │   ├── cpkmakec_2.49.32/       # cpkmakec.exe + CpkMaker.dll (+ deps) - CRI Middleware 2.49.32
│   │   ├── CriFsV2Lib.Cli/         # CriFsCli.exe + DLLs (list/extract CPK)
│   │   └── orbis-pub-cmd/          # orbis-pub-cmd.exe + DLLs/ext (PKG/GP4 PS4)
│   └── scripts/                    # Scripts Python de automação
│       ├── ps4_fpkg_builder.py     # Build final de PKG PS4 (staging + GP4 + img_create)
│       ├── cpk_merge_report.py     # Mapeia/relata merge de tradução vs CPKs originais
│       ├── cpk_merge_plan.py       # Gera plano de aplicação (respeita regras de conflito)
│       ├── cpk_resolve_conflicts.py# Resolve conflitos de mapeamento (prioridade por contexto/lang)
│       ├── cpk_apply_overlay.py    # Aplica overlay traduzido sobre extrações originais
│       └── p5r_patch_validator.py  # Validador de patch (P5R/Atlus)
├── games/
│   └── catherine_full_body_cusa15036/
│       ├── patch_files/            # Arquivos de tradução PT-BR mapeados (fonte do patch)
│       ├── reference_reports/      # Relatórios de mapeamento/conflitos/skips
│       ├── rpa_audit.json          # Auditoria do build final (tamanhos/hash-contexto)
│       └── CUSA15036-final-v2.gp4  # GP4 de referência do build final
├── ATLUS_PLAYBOOK.md               # Regras técnicas validadas (CPK/PKG/PS4/PS5)
├── README.md
└── .gitignore
```

## Módulos

- `core/`: reutilizável entre jogos Atlus. Contém ferramentas e scripts de empacotamento/merge.
- `games/<titulo_id>/`: dados específicos do jogo (arquivos traduzidos, relatórios, GP4/auditoria).

## Catherine: Full Body (PS4 EU CUSA15036)

- Patch PT-BR mapeado: **3.364 arquivos** aplicados sobre `Base.cpk`, `Keyfree.cpk` e `Puzzle.cpk`.
- `Patch.cpk` (textos) mantido/travado em **22.854.176 bytes** (1080 arquivos) no build validado.
- Build final validado: `Catherine_Full_Body_PTBR_FINAL_v2.pkg` (APP completo, passcode `00000000000000000000000000000000`).

## Uso (visão geral)

1. Extrair CPKs originais do jogo base (CriFsCli).
2. Mapear/mesclar tradução para os CPKs corretos (scripts de merge).
3. Reempacotar CPKs com `cpkmakec.exe` (2.49.32) usando os parâmetros validados.
4. Montar staging do APP base completo (com `sce_sys` intacto) e substituir apenas os CPKs.
5. Gerar GP4 e compilar PKG completo com `orbis-pub-cmd.exe img_create` (passcode único).

> Consulte `ATLUS_PLAYBOOK.md` antes de qualquer build.

## Requisitos

- Windows (scripts testados em PowerShell/Python).
- Python 3.x.
- .NET Runtime compatível para `CriFsCli` (build atual: net8.0).
- Espaço em disco: builds de PKG PS4 podem exigir > 100 GB temporários.
