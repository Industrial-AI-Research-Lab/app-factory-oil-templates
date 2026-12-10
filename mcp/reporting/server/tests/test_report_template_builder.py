"""Deterministic HTML construction: no model service, no native PDF libraries."""
import hashlib
import json

import httpx
import pytest

from app.errors import ReportError
from app.report_templates.builder import build_template_impl, compile_html_template, prepare_template_impl
from app.report_templates.builder_models import BuildTemplateRequest, PrepareTemplateRequest
from app.report_templates.validation import render_html


SOURCE = '''<!DOCTYPE html>
<html lang="ru"><head><meta charset="UTF-8"><style>table {border-collapse:collapse}</style></head>
<body><h1>АКТ № 123</h1><p>Дата: 28.10.2026</p><p>Заказчик: ООО «Пример»</p>
<table class="works"><thead><tr><th>Наименование</th><th>Стоимость</th></tr></thead>
<tbody><tr><td>Подготовка отчёта</td><td>10000</td></tr>
<tr><td>Проверка оборудования</td><td>15000</td></tr></tbody></table></body></html>'''.encode()
ORIGIN = "http://example.test"


@pytest.fixture(autouse=True)
def allow_mock_store(monkeypatch):
    monkeypatch.setenv("ALLOW_INSECURE_OBJECT_STORAGE", "true")
    monkeypatch.setenv("REPORTING_UPLOAD_ALLOWED_ORIGINS", ORIGIN)


def sha(source=SOURCE):
    return hashlib.sha256(source).hexdigest()


def build_request(source=SOURCE, **overrides):
    from app.report_templates.html_structure import FormDocument
    doc = FormDocument.parse(source)
    elements, tables = doc.preview()
    def identify(fragment):
        return next(entry['id'] for entry in elements if fragment in entry['text'])
    values = {
        'source_url': ORIGIN + '/source.html', 'source_sha256': sha(source),
        'template_name': 'work_act',
        'template_upload_url': ORIGIN + '/act.html.j2',
        'schema_upload_url': ORIGIN + '/act.schema.json',
        'fields': [
            {'element_id': identify('АКТ №'), 'original_value':'123', 'field_name':'act_number','field_type':'string','label':'Номер акта'},
            {'element_id': identify('Дата:'), 'original_value':'28.10.2026', 'field_name':'act_date','field_type':'date','label':'Дата'},
        ],
        'tables': [{
            'table_id': tables[0]['id'],
            'row_ids': [r['id'] for r in tables[0]['rows'][1:]],
            'field_name': 'works', 'label': 'Выполненные работы',
            'columns': {
                '0': {'field_name': 'name','field_type':'string','label':'Наименование'},
                '1': {'field_name': 'price','field_type':'number','label':'Стоимость'},
            },
        }],
    }
    values.update(overrides)
    return BuildTemplateRequest.model_validate(values)


def test_prepare_ids_deterministic_and_meaningful():
    form = PrepareTemplateRequest(source_url=ORIGIN + '/source.html', source_sha256=sha())
    from app.report_templates.html_structure import FormDocument
    a = FormDocument.parse(SOURCE).preview()
    b = FormDocument.parse(SOURCE).preview()
    assert a == b
    assert any('АКТ № 123' in entry['text'] for entry in a[0])
    assert a[1][0]['rows'][1]['cells'] == ['Подготовка отчёта', '10000']


def test_compile_and_render_table_and_fields():
    request = build_request()
    first, schema_bytes, schema = compile_html_template(SOURCE, request)
    second, _, _ = compile_html_template(SOURCE, request)
    assert first == second
    text = first.decode()
    assert '{% for row in works %}' in text
    assert "{{ row['name'] }}" in text
    assert '{{ act_number }}' in text
    assert '<meta charset="UTF-8">' in text
    assert text.count('{% endfor %}') == 1
    assert 'Проверка оборудования' not in text
    assert schema['fields']['works']['example'][1]['price'] == 15000
    assert json.loads(schema_bytes) == schema
    result = render_html(text, {
        'act_number':'999','act_date':'2026-11-02',
        'works':[{'name':'<script>','price':900},{'name':'Проверка','price':11}]
    })
    assert '&lt;script&gt;' in result
    assert 'Проверка' in result
    assert 'Проверка оборудования' not in result


@pytest.mark.asyncio
async def test_prepare_and_build_put_two_files():
    saved = {}
    def handler(request):
        if request.method == 'GET': return httpx.Response(200, content=SOURCE)
        if request.method == 'PUT':
            saved[request.url.path] = (request.content, request.headers['content-type'])
            return httpx.Response(200)
        return httpx.Response(404)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        p = await prepare_template_impl(PrepareTemplateRequest(source_url=ORIGIN+'/source.html',source_sha256=sha()),client)
        result = await build_template_impl(build_request(),client)
    assert p['source_sha256'] == sha()
    assert result.variables_count == 3
    assert saved['/act.html.j2'][1] == 'text/plain'
    assert saved['/act.schema.json'][1] == 'application/json'
    assert result.template_sha256 == hashlib.sha256(saved['/act.html.j2'][0]).hexdigest()
    assert result.schema_sha256 == hashlib.sha256(saved['/act.schema.json'][0]).hexdigest()


@pytest.mark.asyncio
async def test_invalid_hash_no_upload():
    sent = []
    def handler(request):
        sent.append(request.method)
        return httpx.Response(200, content=SOURCE)
    req = build_request(source_sha256='0'*64)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ReportError) as err:
            await build_template_impl(req, client)
    assert err.value.code == 'SOURCE_CHECKSUM_MISMATCH'
    assert sent == ['GET']


@pytest.mark.parametrize('patch, reason', [
    ({'fields': [{'element_id':'t9999','original_value':'123','field_name':'num','field_type':'string','label':'Number'}], 'tables':[]}, 'unknown_element_id'),
    ({'fields': [{'element_id':'t0001','original_value':'123','field_name':'row','field_type':'string','label':'Number'}], 'tables':[]}, 'invalid_field_name'),
])
def test_invalid_instructions_prevent_upload(patch,reason):
    req = build_request(**patch)
    with pytest.raises(ReportError) as err:
        compile_html_template(SOURCE,req)
    assert err.value.details['reason'] == reason


def test_source_jinja_forbidden():
    from app.report_templates.html_structure import FormDocument
    with pytest.raises(ReportError) as err:
        FormDocument.parse(b'<p>{{ 1+1 }}</p>')
    assert err.value.details['reason'] == 'source_contains_jinja'


def test_meta_refresh_forbidden_but_charset_allowed():
    from app.report_templates.html_structure import FormDocument
    assert FormDocument.parse(b'<meta charset="UTF-8"><p>ok</p>')
    with pytest.raises(ReportError) as err:
        FormDocument.parse(b'<meta http-equiv="refresh" content="0;url=https://example.com">')
    assert err.value.code == 'TEMPLATE_EXTERNAL_RESOURCE'


def test_source_external_resource_forbidden():
    from app.report_templates.html_structure import FormDocument
    with pytest.raises(ReportError) as err:
        FormDocument.parse(b'<img src="https://evil.example/track">')
    assert err.value.code == 'TEMPLATE_EXTERNAL_RESOURCE'


@pytest.mark.asyncio
async def test_failed_second_put_is_reported():
    sent = []
    def handler(request):
        sent.append((request.method, request.url.path))
        if request.method == 'GET':return httpx.Response(200,content=SOURCE)
        if request.url.path.endswith('schema.json'):return httpx.Response(403)
        return httpx.Response(200)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ReportError) as err:
            await build_template_impl(build_request(), client)
    assert err.value.stage == 'upload'
    assert err.value.details['uploaded'] == ['template']
    assert sent[-1][1] == '/act.schema.json'


@pytest.mark.asyncio
async def test_full_build_then_render_html_with_real_worker():
    """Cross-tool flow without LLM, S3 or the native WeasyPrint engine."""
    from app.report_templates.render_tool import render_templated_impl
    from app.report_templates.models import RenderTemplatedRequest
    stored = {'/source.html': SOURCE}

    def handler(request):
        if request.method == 'GET':
            payload = stored.get(request.url.path)
            return httpx.Response(200, content=payload) if payload else httpx.Response(404)
        if request.method == 'PUT':
            stored[request.url.path] = request.content
            return httpx.Response(200)
        return httpx.Response(405)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        built = await build_template_impl(build_request(), client)
        render_request = RenderTemplatedRequest.model_validate({
            'template_url': ORIGIN+'/act.html.j2',
            'template_sha256': built.template_sha256,
            'data': {
                'act_number':'456', 'act_date':'2026-11-02',
                'works': [{'name':'Первая работа', 'price':200}, {'name':'Вторая', 'price':500}],
            },
            'outputs':[{'format':'html','filename':'completed.html','content_type':'text/html','upload_url':ORIGIN+'/completed.html'}],
            'manifest_upload_url':ORIGIN+'/manifest.json',
        })
        result = await render_templated_impl(render_request, client)
    assert result.formats['html'].status == 'ready'
    rendered = stored['/completed.html'].decode()
    assert 'АКТ № 456' in rendered
    assert 'Первая работа' in rendered and 'Вторая' in rendered
    assert '{{' not in rendered and '{%' not in rendered
    assert json.loads(stored['/manifest.json'])['formats']['html']['status'] == 'ready'


def test_external_dtd_is_rejected():
    from app.report_templates.html_structure import FormDocument
    with pytest.raises(ReportError) as err:
        FormDocument.parse(b'<!DOCTYPE html SYSTEM "https://example.com/x.dtd"><p>hello</p>')
    assert err.value.details['reason'] == 'unsupported_doctype'
