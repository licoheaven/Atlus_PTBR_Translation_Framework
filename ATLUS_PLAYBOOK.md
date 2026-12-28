# ATLUS Playbook (PT-BR / PS4 / PS5)

Regras validadas no projeto **Catherine: Full Body (PS4 EU, CUSA15036)** para reaproveitar em futuros projetos Atlus (Persona 4 Golden PS4, Persona 5 Royal PS5, etc.).

## 1) CPK (CRIWARE) - Empacotamento

### Ferramenta validada
- `cpkmakec.exe` **Ver. 2.49.32** + `CpkMaker.dll` (mesma pasta/dependências).

### Parâmetros exatos (validados)
```bat
cpkmakec.exe <pasta_fonte> <saida.cpk> -align=2048 -mode=FILENAME -code=UTF-8 -mask
```

### Observações
- Usar a versão **2.49.32** (compatível com o comportamento observado no projeto).
- **Não** usar packer CPK em Python para este fluxo (tentativas anteriores falharam no boot).
- Manter nomes/estrutura interna conforme o CPK original (o jogo resolve por filename/path interno).
- Para diagnóstico, preferir `CriFsCli list` (não extrair desnecessariamente).

## 2) Regra de ouro PS4/PS5 FPKG (boot / troféus / compatibilidade)

**NUNCA** aplicar um update PKG `v01.01` com passcode `00000000000000000000000000000000` sobre um jogo base dumpado/instalado com passcode diferente.

Isso pode quebrar troféus e **bloquear a inicialização** (boot) no console desbloqueado.

### Procedimento correto (validado)
1. Extrair o **APP base completo** (FPKG/base) preservando `sce_sys` intacto (param.sfo, keystone, troféus, etc.).
2. Substituir **somente** os arquivos internos necessários (ex.: `Base.cpk`, `Keyfree.cpk`, `Puzzle.cpk`, `Patch.cpk`) dentro de `Image0/data/`.
3. Recompilar um **APP completo** (full PKG), com **passcode único**:
   - `00000000000000000000000000000000`
4. Não misturar metadados/eboot/sce_sys de origens diferentes.

### Passcode padrão do projeto
- `00000000000000000000000000000000`

## 3) GP4 / orbis-pub-cmd (PS4)

### Build (validado)
```bat
orbis-pub-cmd.exe img_create --oformat pkg --no_progress_bar <arquivo.gp4> <pasta_saida>
```

### Notas práticas
- Garantir que todos os `orig_path` do GP4 existam antes do build.
- O nome final do PKG pode ser derivado do `content_id`/volume; registrar o caminho real no audit.
- Avisos do `orbis-pub-cmd` podem ocorrer; validar o `exit_code` e a geração do PKG.

## 4) Catherine CUSA15036 - Lições específicas (validadas)

- Ordem de CPK observada no eboot: `Shader.cpk, Base.cpk, Model.cpk, keyfree.cpk, Puzzle.cpk, Patch.cpk` (Patch por último = override).
- `Patch.cpk` funcional/travado: **22.854.176 bytes** (1080 arquivos, gerado por `cpkmakec` 2.49.32 a partir de textos `only_new_texts`).
- Não confundir com `Patch_original.cpk` (160.982.612 B, 74 arquivos) do dump original.
- `ps4_clean_base/` deve permanecer intacto; staging de build deve ser cópia separada.
- Merge v2 aplicado:
  - `Base.cpk`: 2019 overlays
  - `Keyfree.cpk`: 192 overlays
  - `Puzzle.cpk`: 1153 overlays
  - Total: **3364** arquivos mapeados

## 5) Desempenho / Disco (obrigatório em builds pesados)

- Redirecionar `TEMP`/`TMP`/`TMPDIR` para fora do disco `C:` durante builds pesados (PKG/extração/copias grandes).
- Exemplo (PowerShell):
```powershell
$env:TEMP='G:\Catherine_Patch_work\temp_orbis'
$env:TMP='G:\Catherine_Patch_work\temp_orbis'
```
- Preferir staging/build em disco com folga (100+ GB livres).
- Não gravar temporários no `C:` durante automações de build.

## 6) Checklist rápido antes de gerar PKG

- [ ] `Patch.cpk` com tamanho esperado/travado (quando aplicável).
- [ ] CPKs recompilados com `cpkmakec 2.49.32` e parâmetros corretos.
- [ ] Staging montado a partir de cópia limpa do APP base (sem alterar o base original).
- [ ] `sce_sys` intacto e vindo da mesma base.
- [ ] GP4 aponta para staging correto (sem paths stale).
- [ ] `TEMP/TMP` em disco com espaço.
- [ ] Build gera APP completo (não update) com passcode `0000...`.
