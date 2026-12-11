"""Apply the explicit East Asian font to the editable export."""
import re
import sys
from zipfile import ZIP_DEFLATED, ZipFile

source, target = sys.argv[1:3]
family = b"Microsoft YaHei"
font_tags = b'<a:latin typeface="' + family + b'"/><a:ea typeface="' + family + b'"/><a:cs typeface="' + family + b'"/>'
properties = rb"<a:(?:rPr|defRPr|endParaRPr)\b[^>]*(?:/>|>.*?</a:(?:rPr|defRPr|endParaRPr)>)"


def set_typefaces(match):
    value = re.sub(rb'<a:(?:latin|ea|cs)\b[^>]*/>', b'', match[0])
    tag = value.split(b" ", 1)[0].split(b">", 1)[0].rstrip(b"/")[3:]
    if value.endswith(b"/>"):
        return value[:-2] + b">" + font_tags + b"</a:" + tag + b">"
    end = value.rfind(b"</a:")
    link = value.find(b"<a:hlink")
    if 0 <= link < end:
        end = link
    return value[:end] + font_tags + value[end:]


with ZipFile(source) as old, ZipFile(target, "w", ZIP_DEFLATED) as new:
    for item in old.infolist():
        data = old.read(item)
        if re.match(r"ppt/(slides|slideLayouts|slideMasters|notesSlides)/[^/]+\.xml$", item.filename):
            data = re.sub(properties, set_typefaces, data)
        if re.match(r"ppt/theme/theme\d+\.xml$", item.filename):
            data = re.sub(rb'<a:(latin|ea|cs) typeface="[^"]*"(\s*)/>',
                          lambda m: b"<a:" + m[1] + b' typeface="' + family + b'"/>', data)
        new.writestr(item, data)
