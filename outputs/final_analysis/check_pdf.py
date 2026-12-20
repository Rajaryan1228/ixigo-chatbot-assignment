"""Check the two submitted copies using PyMuPDF, without writing files."""
import hashlib
import json
from pathlib import Path

import fitz

folder = Path(__file__).resolve().parent
validation = json.loads((folder / "pdf_validation.json").read_bytes())
for name in validation["paths"]:
    path = folder.parents[1] / name
    if hashlib.sha256(path.read_bytes()).hexdigest() != validation["sha256"]:
        raise ValueError(f"Unexpected PDF digest for {name}")
    with fitz.open(path) as doc:
        if len(doc) != 2 or any(not page.get_text().strip() for page in doc):
            raise ValueError(f"Expected two readable pages in {name}")
        print(name, len(doc), "pages verified")
