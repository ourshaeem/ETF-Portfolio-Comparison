export interface ValidationScenario {
  horizon_months: number;
  qqq_weight: number;
  n_forecasts: number;
  n_nonoverlapping: number;
  first_origin: string;
  last_origin: string;
  coverage_90: number;
  coverage_90_ci_low: number | null;
  coverage_90_ci_high: number | null;
  mean_predicted_loss: number;
  observed_loss_rate: number;
  loss_calibration_gap: number;
  brier_loss: number;
  baseline_brier: number;
  brier_skill: number | null;
  uncertainty_note: string;
}

export interface ValidationStudy {
  schema_version: 1;
  metadata: {
    generated_at_utc: string;
    input_sha256: string;
    price_start: string;
    price_end: string;
    price_rows: number;
    config: { initial: number; n_paths: number; min_train_sessions: number };
  };
  scenarios: ValidationScenario[];
  reliability: {
    horizon_months: number; qqq_weight: number; mean_predicted_loss: number;
    observed_loss_rate: number; n_forecasts: number;
  }[];
}

/** Fail visibly on an invalid/unsupported study instead of drawing misleading bars. */
export function parseValidationStudy(value: unknown): ValidationStudy {
  const study = value as ValidationStudy;
  if (!study || study.schema_version !== 1 || !study.metadata?.price_start || !study.metadata?.price_end
      || !study.metadata?.config || !Array.isArray(study.scenarios) || !Array.isArray(study.reliability)) {
    throw new Error("The saved validation study has an unsupported format.");
  }
  const probability = (n: unknown) => typeof n === "number" && Number.isFinite(n) && n >= 0 && n <= 1;
  const validDate = (date: unknown) => typeof date === "string" && /^\d{4}-\d{2}-\d{2}/.test(date) && Number.isFinite(Date.parse(date));
  if (![study.metadata.price_start, study.metadata.price_end, study.metadata.generated_at_utc].every(validDate)
      || !Number.isFinite(study.metadata.config.initial) || study.metadata.config.initial <= 0
      || !Number.isInteger(study.metadata.config.n_paths) || study.metadata.config.n_paths < 1
      || !Number.isInteger(study.metadata.config.min_train_sessions) || study.metadata.config.min_train_sessions < 1) {
    throw new Error("The saved validation study has invalid study metadata.");
  }
  const keys = new Set<string>();
  for (const row of study.scenarios) {
    const key = `${row.horizon_months}:${row.qqq_weight}`;
    if (keys.has(key) || !Number.isInteger(row.horizon_months) || row.horizon_months <= 0 || !probability(row.qqq_weight)
        || !Number.isInteger(row.n_forecasts) || row.n_forecasts < 1 || !Number.isInteger(row.n_nonoverlapping)
        || row.n_nonoverlapping < 1 || row.n_nonoverlapping > row.n_forecasts
        || !validDate(row.first_origin) || !validDate(row.last_origin)
        || ![row.coverage_90, row.mean_predicted_loss, row.observed_loss_rate].every(probability)
        || (row.coverage_90_ci_low !== null && !probability(row.coverage_90_ci_low))
        || (row.coverage_90_ci_high !== null && !probability(row.coverage_90_ci_high))
        || ((row.coverage_90_ci_low === null) !== (row.coverage_90_ci_high === null))
        || (row.coverage_90_ci_low !== null && row.coverage_90_ci_high !== null && row.coverage_90_ci_low > row.coverage_90_ci_high)) {
      throw new Error("The saved validation study contains invalid or duplicate results.");
    }
    keys.add(key);
  }
  for (const bin of study.reliability) {
    if (!keys.has(`${bin.horizon_months}:${bin.qqq_weight}`) || !probability(bin.mean_predicted_loss)
        || !probability(bin.observed_loss_rate) || !Number.isInteger(bin.n_forecasts) || bin.n_forecasts < 1) {
      throw new Error("The saved validation study contains invalid calibration results.");
    }
  }
  return study;
}
