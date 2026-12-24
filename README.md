# GeoUrban AI

Plugin modular para **QGIS 3.34.8 LTR** voltado à automação cartográfica urbana com inteligência artificial e sincronização cadastral via **Supabase (PostGIS)**.

> **Nota:** `GeoUrban AI` é o codinome de desenvolvimento.

## Arquitetura em 3 camadas

1. **`plugin/geourban_ai/` (QGIS / PyQGIS / Qt5)** — Interface gráfica, Processing Provider, manipulação de camadas, validação de CRS, algoritmos vetoriais e revisão manual.
2. **`ai_engine/` (Python 3.12 independente + GPU)** — Ambiente virtual separado para PyTorch, CUDA, SAMGeo, YOLO e U-Net. Nunca instala dependências de IA dentro do Python do QGIS.
3. **Supabase (`database/`)** — Persistência cadastral com PostgreSQL + PostGIS, autenticação de usuário e políticas RLS.

## Estrutura do repositório

- `plugin/geourban_ai/` — Código do plugin QGIS (`interface`, `core`, `algorithms`, `ai`, `database`, `export`, `processing_provider`).
- `ai_engine/` — Serviço independente de inferência e segmentação raster.
- `tests/` — Testes unitários e de integração.
- `docs/` — Arquitetura, guia de instalação e changelog.

## Documentação

- [Arquitetura](docs/architecture.md)
- [Instalação e Setup](docs/installation.md)
- [Changelog](docs/changelog.md)
