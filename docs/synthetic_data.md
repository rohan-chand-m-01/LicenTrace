# Synthetic data management

LicenTrace uses [Great Generator](https://github.com/GreatDataLabs/great-generator) to create realistic, repeatable descriptive fields for its local demo fixtures. The generator uses Great Generator's local deterministic default (no advisor/model call) and writes only to `data/samples/` by default.

## Generate fixtures

```bash
python scripts/generate_synthetic_data.py
python scripts/generate_synthetic_data.py --seed 7 --vendors 30 --invoices 100 --employees 40
```

The command writes vendors, GST invoices, payslips, a payroll CSV, GSTR-2B fixtures, and `generation_manifest.json`. Repeating the same seed and counts reproduces the generated records.

The output directory can be changed when using the CLI:

```bash
python scripts/generate_synthetic_data.py --seed 7 --output-dir data/samples/review
```

Install API dependencies first with `pip install -r services/api/requirements.txt`. With Docker, rebuild the API image after dependency changes using `docker compose up -d --build api`.

## Manage through the local API

- `GET /demo/synthetic` returns the current generation manifest.
- `POST /demo/synthetic/generate` regenerates the default local fixture set. Pass `seed`, `vendors`, `invoices`, and `employees` to customize it; the API caps row counts to protect the local service.
- The Admin page has the same controls under **Synthetic Data Management**.

Generated data stays local. Great Generator creates synthetic data; it does not anonymize, mask, or de-identify production records. GSTIN checksums, invoice issue scenarios, and payroll/compliance calculations remain controlled by LicenTrace's deterministic code so the data generator does not supply legal values.
