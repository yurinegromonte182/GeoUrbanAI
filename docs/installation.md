# Guia de Instalação e Setup (Windows + QGIS 3.34.8 LTR)

## 1. Pré-requisitos no QGIS

1. Abra o **QGIS 3.34.8 LTR**.
2. Acesse **Complementos → Gerenciar e Instalar Complementos**.
3. Instale:
   - **Plugin Builder 3** (opcional para referência)
   - **Plugin Reloader** (essencial para recarregar alterações sem reiniciar o QGIS)

## 2. Vincular o plugin ao QGIS (sem copiar pastas)

Execute no Prompt de Comando (`cmd`) ou PowerShell (via `cmd /c`) para criar uma junção direta para o perfil padrão do QGIS:

```cmd
mklink /J "%APPDATA%\QGIS\QGIS3\profiles\default\python\plugins\geourban_ai" "c:\Users\yurin\OneDrive\Documentos\geourban\GeoUrbanAI\plugin\geourban_ai"
```

Depois:
1. Reinicie o QGIS (ou ative em **Complementos → Instalados → GeoUrban AI**).
2. Configure o **Plugin Reloader** para recarregar `geourban_ai`.
3. Abra a **Caixa de Ferramentas de Processamento** (`Ctrl+Alt+T`) e procure por **GeoUrban AI**.

## 3. Ambiente independente do Motor de IA (`ai_engine`)

Somente após validar o plugin base no QGIS:

```powershell
cd c:\Users\yurin\OneDrive\Documentos\geourban\GeoUrbanAI\ai_engine
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

Instale PyTorch compatível com CUDA para a RTX 3050 e valide `torch.cuda.is_available()` antes de instalar o `segment-geospatial` (`samgeo`).
