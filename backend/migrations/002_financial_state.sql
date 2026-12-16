-- Preserva linhas legadas incompletas, sem fabricar autoria ou datas.
-- NOT VALID ainda protege cada INSERT e UPDATE a partir desta migração.
ALTER TABLE orders ADD CONSTRAINT orders_financial_state CHECK (
    (status IN ('PENDING', 'NEEDS_REVIEW')
        AND paid_at IS NULL AND confirmed_by IS NULL AND bank_reference IS NULL
        AND rejected_at IS NULL AND rejected_by IS NULL)
    OR (status = 'PAID'
        AND paid_at IS NOT NULL AND paid_at >= created_at
        AND confirmed_by IS NOT NULL AND confirmed_by ~ '[^[:space:]]'
        AND rejected_at IS NULL AND rejected_by IS NULL)
    OR (status = 'REJECTED'
        AND rejected_at IS NOT NULL AND rejected_at >= created_at
        AND rejected_by IS NOT NULL AND rejected_by ~ '[^[:space:]]'
        AND paid_at IS NULL AND confirmed_by IS NULL AND bank_reference IS NULL)
) NOT VALID;

DO $$
BEGIN
    ALTER TABLE orders VALIDATE CONSTRAINT orders_financial_state;
EXCEPTION WHEN check_violation THEN
    RAISE NOTICE 'Há registros históricos para conciliar.';
END $$;
