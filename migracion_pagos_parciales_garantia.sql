-- Residencial EQUISE | Pagos parciales de garantía de alquiler
-- Ejecutar en Supabase SQL Editor después de revisar y respaldar la base.
-- No modifica los importes históricos ni presume que equivalen al alquiler.

ALTER TABLE public.garantias_alquiler
    ADD COLUMN IF NOT EXISTS monto_acordado numeric(14,2);

CREATE TABLE IF NOT EXISTS public.pagos_garantia (
    id bigserial PRIMARY KEY,
    garantia_id bigint NOT NULL REFERENCES public.garantias_alquiler(id) ON DELETE RESTRICT,
    fecha_pago date NOT NULL,
    monto numeric(14,2) NOT NULL CHECK (monto > 0),
    moneda varchar NOT NULL DEFAULT 'BOB',
    medio varchar,
    comprobante varchar,
    observacion text,
    registrado_por varchar,
    es_registro_historico boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_pagos_garantia_garantia_fecha
    ON public.pagos_garantia (garantia_id, fecha_pago, id);

-- Conserva el pago originalmente registrado en cada garantía como antecedente.
-- El importe acordado queda NULL para los registros antiguos porque no se puede
-- deducir con seguridad a partir del alquiler mensual.
INSERT INTO public.pagos_garantia
    (garantia_id, fecha_pago, monto, moneda, medio, comprobante,
     observacion, registrado_por, es_registro_historico)
SELECT g.id, g.fecha_recepcion, g.monto_recibido, COALESCE(g.moneda, 'BOB'),
       g.medio_recepcion, g.comprobante_recepcion,
       'Registro histórico migrado del monto recibido original.',
       g.registrado_por, true
FROM public.garantias_alquiler g
WHERE COALESCE(g.monto_recibido, 0) > 0
  AND NOT EXISTS (
      SELECT 1 FROM public.pagos_garantia p
      WHERE p.garantia_id = g.id AND p.es_registro_historico = true
  );

CREATE OR REPLACE FUNCTION public.registrar_garantia_y_movimiento(p_payload jsonb)
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_id bigint;
    v_apartamento_id bigint;
    v_monto numeric(14,2);
    v_acordado numeric(14,2);
    v_fecha date;
    v_moneda varchar;
    v_persona varchar;
    v_medio varchar;
    v_comprobante varchar;
    v_registrado_por varchar;
BEGIN
    v_apartamento_id := (p_payload->>'apartamento_id')::bigint;
    v_monto := (p_payload->>'monto_recibido')::numeric;
    v_acordado := (p_payload->>'monto_acordado')::numeric;
    v_fecha := (p_payload->>'fecha_recepcion')::date;
    v_moneda := COALESCE(p_payload->>'moneda', 'BOB');
    v_persona := p_payload->>'inquilino_nombre';
    v_medio := p_payload->>'medio_recepcion';
    v_comprobante := p_payload->>'comprobante_recepcion';
    v_registrado_por := p_payload->>'registrado_por';

    IF v_monto IS NULL OR v_monto <= 0 THEN
        RAISE EXCEPTION 'El primer pago de garantía debe ser mayor a cero';
    END IF;
    IF v_acordado IS NULL OR v_acordado <= 0 THEN
        RAISE EXCEPTION 'El monto de garantía acordado debe ser mayor a cero';
    END IF;
    IF v_monto > v_acordado THEN
        RAISE EXCEPTION 'El primer pago supera el monto de garantía acordado';
    END IF;

    INSERT INTO public.garantias_alquiler (
        apartamento_id, inquilino_nombre, fecha_recepcion, monto_recibido,
        moneda, monto_alquiler_referencia, monto_acordado, medio_recepcion,
        comprobante_recepcion, observacion, estado, registrado_por
    ) VALUES (
        v_apartamento_id, v_persona, v_fecha, v_monto, v_moneda,
        COALESCE((p_payload->>'monto_alquiler_referencia')::numeric, 0),
        v_acordado, v_medio, v_comprobante, p_payload->>'observacion',
        'Vigente', v_registrado_por
    ) RETURNING id INTO v_id;

    INSERT INTO public.pagos_garantia
        (garantia_id, fecha_pago, monto, moneda, medio, comprobante, observacion, registrado_por)
    VALUES
        (v_id, v_fecha, v_monto, v_moneda, v_medio, v_comprobante,
         p_payload->>'observacion', v_registrado_por);

    INSERT INTO public.movimientos_tesoreria (
        fecha, direccion, categoria, concepto, monto, moneda, medio,
        comprobante, origen_tipo, origen_id, apartamento_id, persona, registrado_por
    ) VALUES (
        v_fecha, 'ENTRADA', 'GARANTIA_ALQUILER',
        'Recepción inicial de garantía de alquiler', v_monto, v_moneda,
        v_medio, v_comprobante, 'GARANTIA_ALQUILER', v_id,
        v_apartamento_id, v_persona, v_registrado_por
    );
    RETURN v_id;
END;
$$;

CREATE OR REPLACE FUNCTION public.registrar_pago_garantia_y_movimiento(p_payload jsonb)
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_garantia_id bigint;
    v_pago_id bigint;
    v_apartamento_id bigint;
    v_persona varchar;
    v_acordado numeric(14,2);
    v_recibido numeric(14,2);
    v_monto numeric(14,2);
    v_fecha date;
    v_moneda varchar;
    v_medio varchar;
    v_comprobante varchar;
    v_registrado_por varchar;
BEGIN
    v_garantia_id := (p_payload->>'garantia_id')::bigint;
    v_monto := (p_payload->>'monto')::numeric;
    v_fecha := (p_payload->>'fecha_pago')::date;
    IF v_monto IS NULL OR v_monto <= 0 THEN
        RAISE EXCEPTION 'El abono debe ser mayor a cero';
    END IF;

    SELECT apartamento_id, inquilino_nombre, monto_acordado, monto_recibido
      INTO v_apartamento_id, v_persona, v_acordado, v_recibido
      FROM public.garantias_alquiler
     WHERE id = v_garantia_id AND estado = 'Vigente'
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'No existe una garantía vigente para registrar el abono';
    END IF;
    IF v_acordado IS NULL OR v_acordado <= 0 THEN
        RAISE EXCEPTION 'Primero debe establecerse el monto acordado de esta garantía';
    END IF;
    IF v_monto > GREATEST(0, v_acordado - COALESCE(v_recibido, 0)) THEN
        RAISE EXCEPTION 'El abono supera el saldo pendiente de la garantía';
    END IF;

    v_moneda := COALESCE(p_payload->>'moneda', 'BOB');
    v_medio := p_payload->>'medio';
    v_comprobante := p_payload->>'comprobante';
    v_registrado_por := p_payload->>'registrado_por';

    INSERT INTO public.pagos_garantia
        (garantia_id, fecha_pago, monto, moneda, medio, comprobante, observacion, registrado_por)
    VALUES
        (v_garantia_id, v_fecha, v_monto, v_moneda, v_medio, v_comprobante,
         p_payload->>'observacion', v_registrado_por)
    RETURNING id INTO v_pago_id;

    UPDATE public.garantias_alquiler
       SET monto_recibido = COALESCE(monto_recibido, 0) + v_monto
     WHERE id = v_garantia_id;

    INSERT INTO public.movimientos_tesoreria (
        fecha, direccion, categoria, concepto, monto, moneda, medio,
        comprobante, origen_tipo, origen_id, apartamento_id, persona, registrado_por
    ) VALUES (
        v_fecha, 'ENTRADA', 'GARANTIA_ALQUILER',
        'Abono de garantía de alquiler', v_monto, v_moneda, v_medio,
        v_comprobante, 'PAGO_GARANTIA', v_pago_id,
        v_apartamento_id, v_persona, v_registrado_por
    );
    RETURN v_pago_id;
END;
$$;

CREATE OR REPLACE FUNCTION public.actualizar_monto_acordado_garantia(p_garantia_id bigint, p_monto_acordado numeric)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_recibido numeric(14,2);
BEGIN
    IF p_monto_acordado IS NULL OR p_monto_acordado <= 0 THEN
        RAISE EXCEPTION 'El monto acordado debe ser mayor a cero';
    END IF;
    SELECT monto_recibido INTO v_recibido
      FROM public.garantias_alquiler WHERE id = p_garantia_id FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Garantía no encontrada'; END IF;
    IF p_monto_acordado < COALESCE(v_recibido, 0) THEN
        RAISE EXCEPTION 'El monto acordado no puede ser menor al total recibido';
    END IF;
    UPDATE public.garantias_alquiler
       SET monto_acordado = p_monto_acordado
     WHERE id = p_garantia_id;
END;
$$;

CREATE OR REPLACE FUNCTION public.listar_pagos_garantia(p_garantia_id bigint)
RETURNS SETOF public.pagos_garantia
LANGUAGE sql
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT * FROM public.pagos_garantia
    WHERE garantia_id = p_garantia_id
    ORDER BY fecha_pago, id;
$$;

REVOKE ALL ON FUNCTION public.registrar_garantia_y_movimiento(jsonb) FROM PUBLIC, anon;
REVOKE ALL ON FUNCTION public.registrar_pago_garantia_y_movimiento(jsonb) FROM PUBLIC, anon;
REVOKE ALL ON FUNCTION public.actualizar_monto_acordado_garantia(bigint, numeric) FROM PUBLIC, anon;
REVOKE ALL ON FUNCTION public.listar_pagos_garantia(bigint) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.registrar_garantia_y_movimiento(jsonb) TO authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.registrar_pago_garantia_y_movimiento(jsonb) TO authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.actualizar_monto_acordado_garantia(bigint, numeric) TO authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.listar_pagos_garantia(bigint) TO authenticated, service_role;
