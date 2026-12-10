def add_date_table(data):
    sources = [source for source in data["sources"] if "date_basis" in source]
    if not sources:
        return
    fields = {
        "published_date": "Extract",
        "search_published_date": "Search",
        "selected_published_date": "Selected date",
        "date_basis": "Basis",
        "date_limitation": "Reliability limitation",
    }
    used = {table["id"] for table in data["tables"]}
    table_id = "publication_dates"
    while table_id in used:
        table_id += "_"
    data["tables"].append(
        {
            "id": table_id,
            "title": "Publication date provenance",
            "columns": [
                {"key": key, "label": label, "type": "string", "unit": None}
                for key, label in fields.items()
            ],
            "rows": [
                {
                    "values": {key: source[key] for key in fields},
                    "source_ids": [source["id"]],
                }
                for source in sources
            ],
        }
    )
