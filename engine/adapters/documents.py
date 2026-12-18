"""保存各页独立图形。结果使用已提交文件的图片对象和坐标重新装配。"""
import math
from io import BytesIO

from .output_commit import commit_file, check_source
from .pages import page_size, uniform_ratio, compose, raster, Picture, png


def export_pdf(path, pages, options):
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.lib.utils import ImageReader
    from reportlab.lib.units import cm
    width, height = options["width_cm"]*cm, options["height_cm"]*cm
    px, py = page_size(options)
    pdf = Canvas(str(path), pagesize=(width,height), pageCompression=1)
    pdf.setCreator("PixelFlow")
    for pictures in pages:
        for pic in pictures:
            x,y,w,h = pic.box
            pdf.drawImage(ImageReader(BytesIO(pic.data)), x*width/px, height-(y+h)*height/py,
                          width=w*width/px, height=h*height/py, mask="auto")
        pdf.showPage()
    pdf.save()


def export_pptx(path, pages, options):
    from pptx import Presentation
    from pptx.util import Cm
    doc = Presentation()
    doc.slide_width = Cm(options["width_cm"])
    doc.slide_height = Cm(options["height_cm"])
    px, py = page_size(options)
    for pictures in pages:
        slide = doc.slides.add_slide(doc.slide_layouts[6])
        for pic in pictures:
            x,y,w,h = pic.box
            shape = slide.shapes.add_picture(BytesIO(pic.data), round(x*doc.slide_width/px),
                round(y*doc.slide_height/py), max(1,round(w*doc.slide_width/px)), max(1,round(h*doc.slide_height/py)))
            shape.name = pic.name
    doc.save(str(path))


def _anchor(picture, x, y, order):
    from docx.oxml import OxmlElement
    inline = picture._inline
    anchor = OxmlElement("wp:anchor")
    for name, value in {"distT":0, "distB":0, "distL":0, "distR":0, "simplePos":0,
                        "relativeHeight":order, "behindDoc":1, "locked":0,
                        "layoutInCell":1, "allowOverlap":1}.items():
        anchor.set(name, str(value))
    pos = OxmlElement("wp:simplePos")
    pos.set("x", "0")
    pos.set("y", "0")
    anchor.append(pos)
    for axis, offset in (("H", x), ("V", y)):
        position = OxmlElement("wp:position"+axis)
        position.set("relativeFrom", "page")
        value = OxmlElement("wp:posOffset")
        value.text = str(offset)
        position.append(value)
        anchor.append(position)
    for child in list(inline):
        anchor.append(child)
        if child.tag.endswith("}extent"):
            anchor.append(OxmlElement("wp:wrapNone"))
    inline.getparent().replace(inline, anchor)


def export_docx(path, pages, options):
    from docx import Document
    from docx.shared import Cm, Pt, Emu
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    doc = Document()
    section = doc.sections[0]
    section.page_width = Cm(options["width_cm"])
    section.page_height = Cm(options["height_cm"])
    section.top_margin = section.bottom_margin = section.left_margin = section.right_margin = Cm(0)
    width, height = section.page_width, section.page_height
    px, py = page_size(options)
    for page, pictures in enumerate(pages):
        # 用页锚点保留原始分辨率。附加元素按段落居中排列，忽略自由坐标。
        base = doc.add_paragraph()
        base.paragraph_format.page_break_before = page > 0
        base.paragraph_format.space_before = base.paragraph_format.space_after = Pt(0)
        base.paragraph_format.line_spacing = Pt(1)
        for index, pic in enumerate(pictures):
            x,y,w,h = pic.box
            left, top = round(x*width/px), round(y*height/py)
            cx, cy = max(1,round(w*width/px)), max(1,round(h*height/py))
            paragraph = base
            if pic.paragraph:
                paragraph = doc.add_paragraph()
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                fmt = paragraph.paragraph_format
                fmt.space_before = Pt(0)
                fmt.space_after = Pt(0)
                fmt.line_spacing = Emu(cy+Cm(.15))
                if not pictures[index-1].paragraph:
                    base.paragraph_format.line_spacing = Emu(max(Pt(1),top))
            picture = paragraph.add_run().add_picture(BytesIO(pic.data), width=Emu(cx), height=Emu(cy))
            picture._inline.docPr.set("descr", pic.name)
            if not pic.paragraph:
                _anchor(picture, left, top, index+1)
    doc.save(str(path))


def save_document(target, options, *, confirm_overwrite, cancelled, before_commit=None):
    check_source(target)
    members = target.members
    if not members:
        raise ValueError("排版缺少图片")
    count = options["count_per_page"]
    ratio = uniform_ratio(members, options, cancelled=cancelled)
    notes = set()
    def pages():
        for i in range(0, len(members), count):
            if cancelled():
                raise InterruptedError("已取消排版")
            yield compose(members[i:i+count], options, ratio, notes, cancelled)
    export = {"pdf":export_pdf, "pptx":export_pptx, "docx":export_docx}[target.format]
    path = commit_file(target, lambda temp: export(temp, pages(), options),
                       confirm_overwrite=confirm_overwrite, cancelled=cancelled, before_commit=before_commit)
    width, height = page_size(options)
    return {"path": path, "pages": math.ceil(len(members)/count), "width": width, "height": height,
            "format": target.format, "warnings": list(dict.fromkeys([*target.warnings, *sorted(notes)])),
            "details": {"inputs":[m.entry_id for m in members], "count_per_page":count,
                        "size_cm":[options["width_cm"],options["height_cm"]], "ratio":ratio}}


def pdf_pictures(path, index, size):
    from pypdf import PdfReader
    with open(path, "rb") as stream:
        page = PdfReader(stream).pages[index]
        sx, sy = size[0]/float(page.mediabox.width), size[1]/float(page.mediabox.height)
        # 仅解析本应用输出的页面，图形由 drawImage 以独立的 q/cm/Do/Q 写入。
        stack = []
        matrix = [1,0,0,1,0,0]
        for operands, op in page.get_contents().operations:
            if op == b"q":
                stack.append(matrix)
            elif op == b"Q":
                matrix = stack.pop()
            elif op == b"cm":
                matrix = [float(n) for n in operands]
            elif op == b"Do":
                w,_,_,h,x,y = matrix
                image = page.images[str(operands[0])].image
                box = (x*sx, size[1]-(y+h)*sy, w*sx, h*sy)
                yield Picture(png(image.convert("RGBA")),box,"")


def pptx_pictures(path,index,size):
    from pptx import Presentation
    doc = Presentation(path)
    slide = doc.slides[index]
    sx, sy = size[0]/doc.slide_width, size[1]/doc.slide_height
    for shape in slide.shapes:
        box = (shape.left*sx,shape.top*sy,shape.width*sx,shape.height*sy)
        yield Picture(shape.image.blob,box,shape.name)


def docx_pictures(path,index,size):
    from docx import Document
    from docx.oxml.ns import qn
    doc = Document(path)
    sx, sy = size[0]/doc.sections[0].page_width,size[1]/doc.sections[0].page_height
    page = -1
    y = 0
    for para in doc.paragraphs:
        anchors = para._p.xpath(".//wp:anchor")
        if anchors:
            page += 1
            y = float(para.paragraph_format.line_spacing or 0)*sy
        if page != index:
            continue
        for shape in [*anchors,*para._p.xpath(".//wp:inline")]:
            extent = shape.find(qn("wp:extent"))
            w,h = float(extent.get("cx"))*sx,float(extent.get("cy"))*sy
            rel = shape.find(".//"+qn("a:blip")).get(qn("r:embed"))
            if anchors:
                left = float(shape.find(qn("wp:positionH"))[0].text)*sx
                top = float(shape.find(qn("wp:positionV"))[0].text)*sy
            else:
                left,top = (size[0]-w)/2,y
                y += float(para.paragraph_format.line_spacing or 0)*sy
            yield Picture(doc.part.related_parts[rel].blob,(left,top,w,h),"")


def open_page(path, page, record):
    if not 0 <= page < record["pages"]:
        raise ValueError("文档页码超出范围")
    size = record["width"], record["height"]
    read = {"pdf":pdf_pictures, "pptx":pptx_pictures, "docx":docx_pictures}[record["format"]]
    try:
        pictures = list(read(path,page,size))
        if not pictures:
            raise ValueError("页面没有可读取的图形")
        return raster(size,pictures)
    except Exception as exc:
        raise ValueError(f"无法读取已提交文档的第 {page+1} 页，{exc}") from exc
