def request_data():
    return {
        "report_data": {},
        "template_id": "knowledge",
        "template_version": "1.0.0",
        "outputs": [
            {
                "format": "pdf",
                "filename": "Отчёт.pdf",
                "content_type": "application/pdf",
                "upload_url": "https://uploads.test/report?signature=pdf",
            },
            {
                "format": "html",
                "filename": "report.html",
                "content_type": "text/html",
                "upload_url": "https://uploads.test/report?signature=html",
            },
        ],
        "manifest_upload_url": (
            "https://uploads.test/export-manifest.json?signature=manifest"
        ),
    }


def single_output_request_data():
    data = request_data()
    data["outputs"] = data["outputs"][:1]
    return data
