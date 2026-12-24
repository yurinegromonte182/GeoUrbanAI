-- GeoUrban AI — Esquema PostgreSQL + PostGIS para Supabase
-- Execute este script no SQL Editor do seu projeto Supabase.

CREATE EXTENSION IF NOT EXISTS postgis;
SET search_path TO public, extensions;

-- 1. Municípios
CREATE TABLE IF NOT EXISTS public.municipios (
    id BIGSERIAL PRIMARY KEY,
    codigo_ibge TEXT UNIQUE NOT NULL,
    nome TEXT NOT NULL,
    uf CHAR(2) NOT NULL,
    crs_padrao TEXT DEFAULT 'EPSG:31984',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Logradouros
CREATE TABLE IF NOT EXISTS public.logradouros (
    id BIGSERIAL PRIMARY KEY,
    municipio_id BIGINT NOT NULL REFERENCES public.municipios(id) ON DELETE CASCADE,
    codigo TEXT NOT NULL,
    nome TEXT DEFAULT '',
    tipo_via TEXT DEFAULT '',
    largura_m NUMERIC(8,2),
    extensao_m NUMERIC(12,2),
    area_m2 NUMERIC(14,2),
    osm_ids TEXT DEFAULT '',
    atributos JSONB DEFAULT '{}'::jsonb,
    geom geometry(Geometry, 4326) NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (municipio_id, codigo)
);
CREATE INDEX IF NOT EXISTS idx_logradouros_geom ON public.logradouros USING GIST (geom);

-- 3. Quadras
CREATE TABLE IF NOT EXISTS public.quadras (
    id BIGSERIAL PRIMARY KEY,
    municipio_id BIGINT NOT NULL REFERENCES public.municipios(id) ON DELETE CASCADE,
    codigo TEXT NOT NULL,
    area_m2 NUMERIC(14,2),
    perimetro_m NUMERIC(12,2),
    atributos JSONB DEFAULT '{}'::jsonb,
    geom geometry(Geometry, 4326) NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (municipio_id, codigo)
);
CREATE INDEX IF NOT EXISTS idx_quadras_geom ON public.quadras USING GIST (geom);

-- 4. Lotes
CREATE TABLE IF NOT EXISTS public.lotes (
    id BIGSERIAL PRIMARY KEY,
    municipio_id BIGINT NOT NULL REFERENCES public.municipios(id) ON DELETE CASCADE,
    codigo TEXT NOT NULL,
    quadra_cod TEXT DEFAULT '',
    logradouro TEXT DEFAULT '',
    origem TEXT DEFAULT '',
    area_m2 NUMERIC(14,2),
    perimetro_m NUMERIC(12,2),
    testada_est_m NUMERIC(10,2),
    atributos JSONB DEFAULT '{}'::jsonb,
    geom geometry(Geometry, 4326) NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (municipio_id, codigo)
);
CREATE INDEX IF NOT EXISTS idx_lotes_geom ON public.lotes USING GIST (geom);

-- 5. Curvas de Nível
CREATE TABLE IF NOT EXISTS public.curvas_nivel (
    id BIGSERIAL PRIMARY KEY,
    municipio_id BIGINT NOT NULL REFERENCES public.municipios(id) ON DELETE CASCADE,
    codigo TEXT NOT NULL,
    elev NUMERIC(10,2),
    atributos JSONB DEFAULT '{}'::jsonb,
    geom geometry(Geometry, 4326) NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (municipio_id, codigo)
);
CREATE INDEX IF NOT EXISTS idx_curvas_nivel_geom ON public.curvas_nivel USING GIST (geom);

-- 6. Drenagem
CREATE TABLE IF NOT EXISTS public.drenagem (
    id BIGSERIAL PRIMARY KEY,
    municipio_id BIGINT NOT NULL REFERENCES public.municipios(id) ON DELETE CASCADE,
    codigo TEXT NOT NULL,
    stream_typ TEXT DEFAULT '',
    network TEXT DEFAULT '',
    atributos JSONB DEFAULT '{}'::jsonb,
    geom geometry(Geometry, 4326) NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (municipio_id, codigo)
);
CREATE INDEX IF NOT EXISTS idx_drenagem_geom ON public.drenagem USING GIST (geom);

-- 7. Referências de Ortomosaicos / Imagens
CREATE TABLE IF NOT EXISTS public.imagens (
    id BIGSERIAL PRIMARY KEY,
    municipio_id BIGINT NOT NULL REFERENCES public.municipios(id) ON DELETE CASCADE,
    nome TEXT NOT NULL,
    gsd_cm NUMERIC(8,2),
    tiles_url TEXT DEFAULT '',
    bbox geometry(Polygon, 4326),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 8. Histórico de Processamentos
CREATE TABLE IF NOT EXISTS public.processamentos (
    id BIGSERIAL PRIMARY KEY,
    municipio_id BIGINT NOT NULL REFERENCES public.municipios(id) ON DELETE CASCADE,
    camada TEXT NOT NULL,
    registros_enviados INTEGER NOT NULL DEFAULT 0,
    origem TEXT DEFAULT 'qgis_plugin',
    usuario_email TEXT DEFAULT '',
    detalhes JSONB DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Row Level Security (RLS): leitura para SIGWeb, escrita apenas para usuários autenticados
ALTER TABLE public.municipios ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.logradouros ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.quadras ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.lotes ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.curvas_nivel ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.drenagem ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.imagens ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.processamentos ENABLE ROW LEVEL SECURITY;

DO $$
DECLARE
    tbl TEXT;
BEGIN
    FOREACH tbl IN ARRAY ARRAY['municipios', 'logradouros', 'quadras', 'lotes', 'curvas_nivel', 'drenagem', 'imagens']
    LOOP
        EXECUTE format('DROP POLICY IF EXISTS "Leitura publica SIGWeb" ON public.%I;', tbl);
        EXECUTE format('CREATE POLICY "Leitura publica SIGWeb" ON public.%I FOR SELECT USING (true);', tbl);

        EXECUTE format('DROP POLICY IF EXISTS "Escrita autenticada" ON public.%I;', tbl);
        EXECUTE format('CREATE POLICY "Escrita autenticada" ON public.%I FOR ALL TO authenticated USING (true) WITH CHECK (true);', tbl);
    END LOOP;
END $$;

DROP POLICY IF EXISTS "Leitura processamentos autenticado" ON public.processamentos;
CREATE POLICY "Leitura processamentos autenticado" ON public.processamentos
    FOR SELECT TO authenticated USING (true);

DROP POLICY IF EXISTS "Insercao processamentos autenticado" ON public.processamentos;
CREATE POLICY "Insercao processamentos autenticado" ON public.processamentos
    FOR INSERT TO authenticated WITH CHECK (true);

-- Visões GeoJSON prontas para consumo rápido no SIGWeb via REST
CREATE OR REPLACE VIEW public.vw_sigweb_camadas AS
SELECT 'lotes' AS camada, id, municipio_id, codigo, ST_AsGeoJSON(geom)::jsonb AS geojson,
       jsonb_build_object('codigo', codigo, 'quadra_cod', quadra_cod, 'logradouro', logradouro, 'origem', origem, 'area_m2', area_m2, 'perimetro_m', perimetro_m, 'testada_est_m', testada_est_m) AS props
FROM public.lotes
UNION ALL
SELECT 'quadras', id, municipio_id, codigo, ST_AsGeoJSON(geom)::jsonb,
       jsonb_build_object('codigo', codigo, 'area_m2', area_m2, 'perimetro_m', perimetro_m)
FROM public.quadras
UNION ALL
SELECT 'logradouros', id, municipio_id, codigo, ST_AsGeoJSON(geom)::jsonb,
       jsonb_build_object('codigo', codigo, 'nome', nome, 'tipo_via', tipo_via, 'largura_m', largura_m, 'extensao_m', extensao_m, 'area_m2', area_m2)
FROM public.logradouros
UNION ALL
SELECT 'curvas_nivel', id, municipio_id, codigo, ST_AsGeoJSON(geom)::jsonb,
       jsonb_build_object('codigo', codigo, 'elev', elev)
FROM public.curvas_nivel
UNION ALL
SELECT 'drenagem', id, municipio_id, codigo, ST_AsGeoJSON(geom)::jsonb,
       jsonb_build_object('codigo', codigo, 'stream_typ', stream_typ, 'network', network)
FROM public.drenagem;

GRANT USAGE ON SCHEMA public TO anon, authenticated;
GRANT SELECT ON public.municipios, public.logradouros, public.quadras, public.lotes, public.curvas_nivel, public.drenagem, public.imagens TO anon, authenticated;
GRANT INSERT, UPDATE, DELETE ON public.municipios, public.logradouros, public.quadras, public.lotes, public.curvas_nivel, public.drenagem, public.imagens, public.processamentos TO authenticated;
GRANT SELECT ON public.processamentos TO authenticated;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO authenticated;
GRANT SELECT ON public.vw_sigweb_camadas TO anon, authenticated;

-- Município inicial de exemplo (Junco do Seridó - PB)
INSERT INTO public.municipios (codigo_ibge, nome, uf, crs_padrao)
VALUES ('2507804', 'Junco do Seridó', 'PB', 'EPSG:31984')
ON CONFLICT (codigo_ibge) DO NOTHING;

-- Atualiza o cache da API PostgREST imediatamente
NOTIFY pgrst, 'reload schema';

-- Confirmação visual das tabelas criadas
SELECT table_name
FROM information_schema.tables
WHERE table_schema = 'public'
  AND table_name IN ('municipios', 'logradouros', 'quadras', 'lotes', 'curvas_nivel', 'drenagem', 'imagens', 'processamentos')
ORDER BY table_name;
