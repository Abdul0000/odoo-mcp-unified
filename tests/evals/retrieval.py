"""Compare lexical and optional semantic retrieval on synthetic Odoo examples."""
import json
import math
import os
from collections import Counter

import httpx

from odoo_agent_server.services.odoo_code_search_service import _bm25, _terms


CORPUS = {
    "views/invoice.xml": "Invoice form view contains the Payment Terms field and customer due date.",
    "models/invoice.py": "account.move computes amount residual after applying payments and credit reconciliation.",
    "static/src/pos/payment.js": "Point of Sale OWL PaymentScreen suppresses checkout button for unpaid cart.",
    "report/receipt.xml": "The QWeb template formats a printed sales receipt and footer.",
    "models/stock.py": "Inventory transfers reserve products for outgoing deliveries and mark stock moves done.",
    "security/rules.xml": "Record rules limit which companies can view customer invoice records.",
}
QUERIES = (
    ("Locate the screen button hidden at checkout", "static/src/pos/payment.js"),
    ("Where is account.move residual computed?", "models/invoice.py"),
    ("Which rule restricts invoices by company?", "security/rules.xml"),
    ("Change footer on printed sales slips", "report/receipt.xml"),
    ("Find payment terms in the invoice form", "views/invoice.xml"),
    ("Where does warehouse shipment availability get allocated?", "models/stock.py"),
)


def rrf(*rankings):
    fused = Counter()
    for ranking in rankings:
        for index, source in enumerate(ranking, 1):
            fused[source] += 1 / (60 + index)
    return sorted(fused, key=lambda source: (-fused[source], source))


def cosine(a, b):
    return sum(x*y for x, y in zip(a, b)) / max(math.sqrt(sum(x*x for x in a) * sum(y*y for y in b)), 1e-12)


def measure(embed=None):
    docs = [{"path": name, "lexical_terms": Counter(_terms(value))} for name, value in CORPUS.items()]
    rankings = {"bm25": []}
    if embed:
        inputs = list(CORPUS.values()) + [query for query, _ in QUERIES]
        values = embed(inputs)
        if len(values) != len(inputs):
            raise ValueError("Embedding result count does not match inputs")
        rankings.update(semantic=[], hybrid_rrf=[])
    for index, (query, expected) in enumerate(QUERIES):
        lexical = _bm25(docs, [query])
        ranked = sorted(lexical, key=lambda item: (-lexical[item], item))
        rankings["bm25"].append((ranked, expected))
        if embed:
            vector = values[index + len(CORPUS)]
            semantic = [path for _, path in sorted(
                ((-cosine(vector, doc_vector), path) for path, doc_vector in zip(CORPUS, values[:len(CORPUS)])))]
            rankings["semantic"].append((semantic, expected))
            rankings["hybrid_rrf"].append((rrf(ranked, semantic), expected))
    results = {}
    for name, rows in rankings.items():
        inverse_ranks = [1 / (ranked.index(expected)+1) if expected in ranked else 0 for ranked, expected in rows]
        results[name] = {"recall_at_3": sum(expected in ranked[:3] for ranked, expected in rows) / len(rows),
                         "mrr": sum(inverse_ranks) / len(rows), "cases": len(rows)}
    return results


def main():
    model = os.getenv("ODOO_AGENT_EVAL_EMBEDDING_MODEL")
    if not model:
        print(json.dumps(measure()))
        return
    key = os.environ["OPENAI_API_KEY"]
    with httpx.Client(timeout=60) as client:
        def embed(inputs):
            response = client.post("https://api.openai.com/v1/embeddings", headers={"Authorization": f"Bearer {key}"},
                                   json={"model": model, "input": inputs})
            response.raise_for_status()
            return [row["embedding"] for row in sorted(response.json()["data"], key=lambda row: row["index"])]

        print(json.dumps(measure(embed)))


if __name__ == "__main__":
    main()
