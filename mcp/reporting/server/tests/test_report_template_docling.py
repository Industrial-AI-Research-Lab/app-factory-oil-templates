"""Docling structural variants; no Docling/WeasyPrint/LLM installation needed."""
import hashlib
import json
from copy import deepcopy
from pathlib import Path

import httpx
import pytest

from app.errors import ReportError
from app.report_templates.builder import build_template_impl, prepare_template_impl
from app.report_templates.builder_models import BuildTemplateRequest, PrepareTemplateRequest
from app.report_templates.docling_structure import normalize_docling_document
from app.report_templates.html_structure import FormDocument
from app.report_templates.validation import render_html

FIXTURE = Path(__file__).parent / 'fixtures' / 'docling_report.json'
SOURCE = FIXTURE.read_bytes()
URL = 'http://example.test/document.docling.json'


@pytest.fixture(autouse=True)
def allow_store(monkeypatch):
    monkeypatch.setenv('REPORTING_UPLOAD_ALLOWED_ORIGINS', 'http://example.test')
    monkeypatch.setenv('ALLOW_INSECURE_OBJECT_STORAGE', 'true')


def sha(source):
    return hashlib.sha256(source).hexdigest()


def preview(source=SOURCE):
    html, warnings, version = normalize_docling_document(source)
    elements, tables = FormDocument.parse(html).preview()
    return html, elements, tables, warnings, version


def test_actual_docling_document_preserves_order_and_avoids_furniture():
    html_bytes, elements, tables, warnings, version = preview()
    assert version == '1.10.0'
    assert 'furniture_omitted' in warnings
    content = html_bytes.decode('utf-8')
    assert 'X-Amz' not in content
    assert 'REDACTED' not in content
    assert content.index('Акт выполненных работ') < content.index('Дата:')
    assert content.index('Дата:') < content.index('Заказчик:')
    assert content.index('Заказчик:') < content.index('Выполненные работы')
    assert content.index('Выполненные работы') < content.index('Наименование')
    assert content.index('Наименование') < content.index('Итого:')
    assert tables == [{'id':'table_001', 'rows':[
        {'id':'r0001','cells':['Наименование','Стоимость']},
        {'id':'r0002','cells':['Подготовка отчёта','10000']},
        {'id':'r0003','cells':['Проверка оборудования','15000']},
    ]}]
    assert next(e for e in elements if e['text'].startswith('Дата:'))['source_ref'] == '#/texts/1'
    assert next(e for e in elements if e['text'].startswith('Дата:'))['page_no'] == 1
    assert preview()[1:3] == (elements, tables)  # stable IDs


@pytest.mark.asyncio
async def test_prepare_and_build_docling_upload_and_render():
    html, elements, tables, _, _ = preview()
    def node(fragment):
        return next(e['id'] for e in elements if fragment in e['text'])
    source_digest = sha(SOURCE)
    request = BuildTemplateRequest.model_validate({
        'source_format':'docling_json', 'source_url':URL, 'source_sha256':source_digest,
        'template_name':'act_docling',
        'template_upload_url':'http://example.test/act.html.j2',
        'schema_upload_url':'http://example.test/act.schema.json',
        'fields': [
            {'element_id':node('Дата:'),'original_value':'2026-11-02','field_name':'date','field_type':'date','label':'Дата'},
            {'element_id':node('Заказчик:'),'original_value':'ООО Пример','field_name':'customer','field_type':'string','label':'Заказчик'},
            {'element_id':node('Итого:'),'original_value':'25000','field_name':'total','field_type':'number','label':'Итого'},
        ],
        'tables':[{'table_id':'table_001','row_ids':['r0002','r0003'],'field_name':'works','label':'Работы',
            'columns':{'0':{'field_name':'name','field_type':'string','label':'Наименование'},
                       '1':{'field_name':'price','field_type':'number','label':'Стоимость'}}}]
    })
    saved={}
    def handler(request):
        if request.method=='GET':
            return httpx.Response(200,content=SOURCE)
        saved[request.url.path]=(request.content,request.headers.get('content-type'))
        return httpx.Response(200)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        prepared = await prepare_template_impl(PrepareTemplateRequest(
            source_url=URL,source_sha256=source_digest,source_format='docling_json'),client)
        result = await build_template_impl(request,client)
    assert prepared['docling_version']=='1.10.0'
    assert prepared['tables'] == tables
    assert result.variables_count == 4
    assert saved['/act.html.j2'][1]=='text/plain'
    assert saved['/act.schema.json'][1]=='application/json'
    rendered=render_html(saved['/act.html.j2'][0].decode(),{
        'date':'2026-11-03','customer':'ООО Новое', 'total':30,
        'works':[{'name':'A','price':10},{'name':'B','price':20}]})
    assert '2026-11-03' in rendered and 'ООО Новое' in rendered
    assert 'Подготовка отчёта' not in rendered
    assert 'Проверка оборудования' not in rendered
    assert '<td>A</td>' in rendered and '<td>B</td>' in rendered
    schema=json.loads(saved['/act.schema.json'][0])
    assert schema['fields']['total']['example']==25000
    assert len(schema['fields']['works']['example'])==2


def test_optional_keys_nested_groups_and_fallback_grid():
    sample = json.loads(SOURCE)
    sample.pop('furniture',None)
    sample.pop('pages',None)
    sample.pop('key_value_items',None)
    sample.pop('form_items',None)
    sample['texts'][1].pop('prov',None)
    sample['texts'][1].pop('text',None)  # use orig as a fallback
    sample['body']['children'].insert(0,{'$ref':'#/groups/2'})
    sample['groups'].append({'label':'ordered_list','children':[{'$ref':'#/texts/6'}]})
    sample['texts'].append({'label':'list_item','text':'Дополнительный пункт'})
    sample['tables'][0]['data'].pop('table_cells')
    html, elements, tables, warnings, _ = preview(json.dumps(sample,ensure_ascii=False).encode())
    assert 'Дополнительный пункт' in html.decode()
    assert '<ol' in html.decode()
    assert tables[0]['rows'][1]['cells']==['Подготовка отчёта','10000']
    assert 'table_grid_fallback:#/tables/0' in warnings
    assert any(e['text']=='Дата: 2026-11-02' for e in elements)


def test_merged_header_cells_preserve_spans():
    doc={'schema_name':'DoclingDocument','body':{'children':[{'$ref':'#/tables/0'}]},
        'tables':[{'data':{'num_rows':2,'num_cols':2,'table_cells':[
            {'text':'Общий заголовок','start_row_offset_idx':0,'start_col_offset_idx':0,'col_span':2,'column_header':True},
            {'text':'A','start_row_offset_idx':1,'start_col_offset_idx':0},
            {'text':'B','start_row_offset_idx':1,'start_col_offset_idx':1},
        ]}}]}
    html, *_ = preview(json.dumps(doc).encode())
    assert '<th colspan="2">Общий заголовок</th>' in html.decode()
    assert len(FormDocument.parse(html).preview()[1][0]['rows'][0]['cells'])==1


@pytest.mark.parametrize('change,reason',[
    (lambda d: d.pop('body'), 'docling_missing_body'),
    (lambda d: d['tables'][0].pop('data'), 'docling_table_missing_data'),
    (lambda d: d['body']['children'].append({'$ref':'#/groups/999'}), None),
    (lambda d: d['groups'][0]['children'].append({'$ref':'#/groups/0'}), 'docling_reference_cycle'),
])
def test_missing_optional_vs_invalid_structure(change,reason):
    doc=json.loads(SOURCE)
    change(doc)
    if reason is None:
        _html,_elements,_tables,warnings,_ = preview(json.dumps(doc).encode())
        assert 'missing_reference:groups/999' in warnings
    else:
        with pytest.raises(ReportError) as exc:
            preview(json.dumps(doc).encode())
        assert exc.value.details.get('reason') == reason


def test_source_invalid_and_not_docling():
    with pytest.raises(ReportError):
        normalize_docling_document(b'{"not": "docling"}')
    with pytest.raises(ReportError):
        normalize_docling_document(b'{')


def test_repeated_table_row_crossed_by_rowspan_is_rejected():
    doc={'schema_name':'DoclingDocument','body':{'children':[{'$ref':'#/tables/0'}]},
        'tables':[{'data':{'num_rows':3,'num_cols':2,'table_cells':[
            {'text':'Header A','start_row_offset_idx':0,'start_col_offset_idx':0,'column_header':True},
            {'text':'Header B','start_row_offset_idx':0,'start_col_offset_idx':1,'column_header':True},
            {'text':'shared','start_row_offset_idx':1,'start_col_offset_idx':0,'row_span':2},
            {'text':'A','start_row_offset_idx':1,'start_col_offset_idx':1},
            {'text':'B','start_row_offset_idx':2,'start_col_offset_idx':1},
        ]}}]}
    raw=json.dumps(doc).encode()
    request=BuildTemplateRequest.model_validate({
        'source_url':URL,'source_sha256':sha(raw),'source_format':'docling_json',
        'template_name':'bad_rowspan','template_upload_url':'http://example.test/a.j2',
        'schema_upload_url':'http://example.test/a.json',
        'fields':[], 'tables':[{'table_id':'table_001','row_ids':['r0002','r0003'],
        'field_name':'items','label':'Items','columns':{
            '0':{'field_name':'name','field_type':'string','label':'Name'}}}],
    })
    from app.report_templates.builder import compile_html_template
    html, *_ = normalize_docling_document(raw)
    with pytest.raises(ReportError) as exc:
        compile_html_template(html, request)
    assert exc.value.details.get('reason') == 'repeated_row_has_rowspan'


def test_rich_table_cell_ref_fallback():
    doc={'schema_name':'DoclingDocument','body':{'children':[{'$ref':'#/tables/0'}]},
         'texts':[{'text':'Text inside rich table cell'}],
         'tables':[{'data':{'num_rows':1,'num_cols':1,'table_cells':[
             {'ref':{'$ref':'#/texts/0'},'text':'',
             'start_row_offset_idx':0,'start_col_offset_idx':0}]}}]}
    html, _, tables, warnings, _ = preview(json.dumps(doc).encode())
    assert 'Text inside rich table cell' in html.decode()
    assert tables[0]['rows'][0]['cells']==['Text inside rich table cell']
    assert not warnings
