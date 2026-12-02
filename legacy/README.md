# legacy/ (reference only)

First-generation code and data, kept while useful parts are ported into `src/`.

- `integrations/`, `utils/`, `scripts/`: scripts that call the NetBox API directly at import
  time. They are not packaged, linted or tested.
- `static_inventory/`: an earlier, smaller dataset. It overlaps `data/` but also defines some
  objects that `data/` references and does not yet define (tenants, contacts, rack types, VRFs…).
- `api_details.py`: notes on NetBox API endpoint names.

Delete this folder once the loader in `src/` covers everything here.
