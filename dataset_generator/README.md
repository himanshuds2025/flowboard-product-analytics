# Flowboard Product Analytics Dataset Generator

This generator creates a fictional but internally connected B2B SaaS product-analytics dataset.

## Business

Flowboard is a fictional B2B project-collaboration product.

The data supports analysis of:

- activation
- D1/D7/D30 retention
- onboarding funnel
- project/task adoption
- collaboration
- segmentation
- subscription conversion
- product experiments
- product-change analysis

## Output

Five logical tables are produced:

1. `users`
2. `events`
3. `experiments`
4. `product_changes`
5. `sessions`

Both CSV and Parquet are produced by default.

## Relationships

```text
users
  |
  +---- experiments
  |
  +---- sessions
           |
           +---- events
```

`product_changes` is the product-history table.

The generator creates users first. Experiments, sessions and events are then generated from those users.

## Why this is not independent random data

The generator uses latent user behavior traits internally:

- activation propensity
- engagement propensity
- monetization propensity
- price sensitivity
- collaboration propensity
- churn propensity

Those traits are NOT written into the user table.

They influence downstream behavior so the data contains realistic correlations rather than independent random columns.

Examples:

- engaged users tend to have more active days.
- activated users are more likely to create projects.
- collaborative users are more likely to comment/invite.
- engagement and collaboration influence monetization.
- price sensitivity influences subscription conversion.
- churn propensity influences return behavior.

## Hard integrity checks

The program stops if it finds:

- orphan user IDs
- orphan session IDs
- duplicate IDs
- events before signup
- events outside their sessions
- non-monotonic event timestamps
- invalid experiment variants
- experiment events before assignment
- experiment variant mismatches
- task completions without task creation
- task references to nonexistent projects
- comments/mentions against nonexistent projects
- invitation acceptance without invitation creation
- subscription cancellation without subscription
- missing core event types
- incomplete D30 observation coverage

## Installation

```bash
pip install numpy pandas pyarrow
```

## Run

```bash
python generate_product_analytics_data.py
```

The output directory will be:

```text
product_analytics_dataset/
```

## BigQuery

For BigQuery, Parquet is the preferred format because it is compressed and typed.

CSV is also provided for inspection and conventional loading.

The generator does NOT calculate retention, activation, funnel conversion, LTV, or other analytical metrics. Those are intentionally left for SQL/Python/dbt.

The raw event stream is the analytical source.
