# Arquitetura — GeoUrban AI

## Princípios de projeto

1. **Separação total entre UI e lógica GIS:** nenhum módulo em `algorithms/` pode importar `interface/`.
2. **IA isolada do QGIS:** `ai_engine/` roda em seu próprio `.venv` com Python 3.12 + PyTorch/CUDA, comunicando-se com o plugin via troca de arquivos (GeoTIFF / máscaras / GeoJSON).
3. **Processamento em blocos (*tiles*):** ortomosaicos grandes são fatiados com sobreposição (*overlap*) para respeitar memória RAM e VRAM (6 GB) e evitar cortes de feições nas bordas.
4. **Segurança e integridade cadastral:** resultados intermediários são sempre salvos localmente antes de sincronizar. Nenhuma chave `service_role` fica no plugin.

## Fluxo de dados

```text
Ortomosaico GeoTIFF
   │
   ▼
[plugin/geourban_ai/ai/raster_tiles.py]  --> recorte em blocos com overlap
   │
   ▼
[ai_engine/inference_service.py]          --> segmentação (SAMGeo / YOLO / U-Net)
   │
   ▼
[plugin/geourban_ai/algorithms/]          --> poligonização, vias, quadras, lotes, topologia
   │
   ▼
Revisão manual no QGIS + Export GeoPackage
   │
   ▼
[plugin/geourban_ai/database/sync.py]     --> upsert seguro no Supabase (PostGIS)
```

## Responsabilidades por pacote (`plugin/geourban_ai/`)

| Pasta | Responsabilidade |
| :--- | :--- |
| `interface/` | DockWidget, diálogos e estilos Qt5 |
| `core/` | Configurações, logger no QGIS, validações de CRS/atributos e `QgsTask` |
| `algorithms/` | Algoritmos GIS puros (`buildings`, `roads`, `blocks`, `parcels`, `geometry`) |
| `ai/` | Fatiamento de raster e comunicação com o `ai_engine` |
| `database/` | Autenticação, serialização GeoJSON e sincronização com Supabase |
| `export/` | Exportação padronizada para GeoPackage e GeoJSON |
| `processing_provider/` | Exposição dos algoritmos na Caixa de Ferramentas do QGIS |
