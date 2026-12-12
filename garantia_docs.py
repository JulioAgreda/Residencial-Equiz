import io, os
from datetime import datetime, timedelta, timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import A5
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader
from PIL import Image, ImageDraw, ImageFont
_DIR=os.path.dirname(os.path.abspath(__file__))
_LOGO=os.path.join(_DIR,"assets","logo_equise_horizontal.png")
_AZUL=colors.HexColor("#102F50"); _DORADO=colors.HexColor("#C99A3B")
_CLARO=colors.HexColor("#EDF3F8"); _GRIS=colors.HexColor("#526273")
_ZONA_BOLIVIA=timezone(timedelta(hours=-4))
def _bs(v):
    try: return f"Bs {float(v or 0):,.2f}"
    except (TypeError,ValueError): return "Bs 0.00"
def construir_datos_recibo_garantia(garantia, apartamento):
    g=garantia or {}; a=apartamento or {}; monto=float(g.get("monto_recibido") or 0)
    return {"numero_recibo":str(g.get("numero_recibo") or g.get("comprobante_recepcion") or f'REC-G-{int(g.get("id") or 0):06d}'),
    "fecha_emision":datetime.now(_ZONA_BOLIVIA).strftime("%d/%m/%Y %H:%M"),"apartamento":a.get("codigo") or str(g.get("apartamento_id") or "—"),
    "inquilino":g.get("inquilino_nombre") or "—","fecha_pago":str(g.get("fecha_recepcion") or "—"),
    "metodo_pago":g.get("medio_recepcion") or "—","comprobante":g.get("comprobante_recepcion") or "—",
    "concepto":"Depósito de garantía de alquiler","estado":g.get("estado") or "Vigente","monto":monto,
    "monto_acordado":float(g.get("monto_alquiler_referencia") or monto),
    "recibido_por":g.get("registrado_por") or "—","observacion":g.get("observacion") or ""}
def generar_recibo_garantia_pdf(d):
    b=io.BytesIO(); c=canvas.Canvas(b,pagesize=A5); w,h=A5; m=12*mm
    c.setFillColor(_AZUL); c.rect(0,h-34*mm,w,34*mm,fill=1,stroke=0)
    if os.path.exists(_LOGO):
        try: c.drawImage(ImageReader(_LOGO),m,h-29*mm,width=67*mm,height=22*mm,preserveAspectRatio=True,mask="auto")
        except Exception: pass
    c.setFillColor(_DORADO); c.rect(0,h-35*mm,w,1.5*mm,fill=1,stroke=0)
    c.setFillColor(colors.white); c.setFont("Helvetica-Bold",10); c.drawRightString(w-m,h-13*mm,"RECIBO DE PAGO")
    c.setFont("Helvetica-Bold",15); c.drawRightString(w-m,h-21*mm,"GARANTÍA")
    y=h-43*mm; c.setFillColor(_GRIS); c.setFont("Helvetica-Bold",8); c.drawString(m,y,"RECIBO N.º")
    c.setFillColor(_AZUL); c.setFont("Helvetica-Bold",9); c.drawString(m+23*mm,y,d["numero_recibo"])
    c.setFillColor(_GRIS); c.setFont("Helvetica",7); c.drawRightString(w-m,y,"Emisión: "+d["fecha_emision"])
    y-=9*mm; c.setFillColor(_CLARO); c.roundRect(m,y-23*mm,w-2*m,27*mm,3*mm,fill=1,stroke=0)
    yy=y-3*mm
    for label,key in [("APARTAMENTO","apartamento"),("INQUILINO","inquilino"),("PERIODO / CONCEPTO","concepto")]:
        c.setFillColor(_AZUL); c.setFont("Helvetica-Bold",7.5); c.drawString(m+4*mm,yy,label)
        c.setFillColor(colors.HexColor("#263746")); c.setFont("Helvetica",8); c.drawString(m+39*mm,yy,str(d[key])[:58]); yy-=7*mm
    y-=34*mm
    for label,key in [("FECHA DE PAGO","fecha_pago"),("MÉTODO DE PAGO","metodo_pago"),("COMPROBANTE","comprobante"),("RECIBIDO POR","recibido_por"),("ESTADO DE GARANTÍA","estado")]:
        c.setFillColor(_GRIS); c.setFont("Helvetica-Bold",7); c.drawString(m+2*mm,y,label)
        c.setFillColor(colors.HexColor("#263746")); c.setFont("Helvetica",8); c.drawString(m+57*mm,y,str(d[key])[:55]); y-=7*mm
    y-=2*mm; c.setStrokeColor(_DORADO); c.line(m,y,w-m,y); y-=8*mm
    c.setFillColor(_CLARO); c.roundRect(m,y-20*mm,w-2*m,24*mm,3*mm,fill=1,stroke=1)
    c.setFillColor(_AZUL); c.setFont("Helvetica-Bold",8); c.drawString(m+5*mm,y+.5*mm,"MONTO DE GARANTÍA RECIBIDO")
    c.setFont("Helvetica-Bold",21); c.drawString(m+5*mm,y-11*mm,_bs(d["monto"]))
    y-=29*mm; c.setFillColor(colors.HexColor("#F5F7F9")); c.roundRect(m,y-17*mm,w-2*m,19*mm,2*mm,fill=1,stroke=0)
    yy=y-4*mm
    for label,value in [("Monto de garantía acordado:",_bs(d["monto_acordado"])),("Monto recibido:",_bs(d["monto"])),("Estado:",str(d["estado"]).upper())]:
        c.setFillColor(_GRIS); c.setFont("Helvetica",7); c.drawString(m+4*mm,yy,label)
        c.setFillColor(_AZUL); c.setFont("Helvetica-Bold",7); c.drawRightString(w-m-4*mm,yy,value); yy-=5.5*mm
    if d.get("observacion"):
        y-=22*mm; c.setFillColor(_GRIS); c.setFont("Helvetica-Bold",7); c.drawString(m,y,"OBSERVACIONES")
        c.setFillColor(colors.black); c.setFont("Helvetica",7); c.drawString(m,y-5*mm,str(d["observacion"])[:100])
    c.setStrokeColor(_DORADO); c.line(m,16*mm,w-m,16*mm); c.setFillColor(_AZUL); c.setFont("Helvetica-Bold",8)
    c.drawCentredString(w/2,11*mm,"EQUISE · EDIFICIO RESIDENCIAL"); c.setFont("Helvetica-Oblique",8)
    c.drawCentredString(w/2,6.5*mm,"¡Gracias por su pago!"); c.save(); return b.getvalue()
def generar_recibo_garantia_png(d):
    W,H=1200,1900; im=Image.new("RGB",(W,H),"white"); p=ImageDraw.Draw(im)
    azul="#102F50"; dorado="#C99A3B"; claro="#EDF3F8"
    def f(sz,bold=False):
        paths=[os.path.join(_DIR,"assets","fonts","DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
        for path in paths:
            try:return ImageFont.truetype(path,sz)
            except Exception:pass
        return ImageFont.load_default()
    p.rectangle((0,0,W,260),fill=azul)
    if os.path.exists(_LOGO):
        logo=Image.open(_LOGO).convert("RGB"); logo.thumbnail((570,190)); im.paste(logo,(65,30))
    p.rectangle((0,258,W,270),fill=dorado); p.text((790,75),"RECIBO DE PAGO",font=f(28,True),fill="white"); p.text((790,125),"GARANTÍA",font=f(43,True),fill="white")
    y=320; p.text((70,y),f'RECIBO N.º  {d["numero_recibo"]}',font=f(24,True),fill=azul); p.text((700,y),"Emisión: "+d["fecha_emision"],font=f(19),fill="#526273")
    y+=80; p.rounded_rectangle((65,y,1135,y+220),radius=25,fill=claro)
    for label,key in [("APARTAMENTO","apartamento"),("INQUILINO","inquilino"),("PERIODO / CONCEPTO","concepto")]:
        p.text((95,y+25),label,font=f(20,True),fill=azul); p.text((400,y+25),str(d[key])[:55],font=f(22),fill="#263746"); y+=65
    y+=190
    for label,key in [("FECHA DE PAGO","fecha_pago"),("MÉTODO DE PAGO","metodo_pago"),("COMPROBANTE","comprobante"),("RECIBIDO POR","recibido_por"),("ESTADO DE GARANTÍA","estado")]:
        p.text((85,y),label,font=f(20,True),fill="#526273"); p.text((500,y),str(d[key])[:50],font=f(22),fill="#263746"); y+=65
    y+=25; p.rounded_rectangle((65,y,1135,y+240),radius=25,fill=claro,outline=azul,width=4)
    p.text((105,y+35),"MONTO DE GARANTÍA RECIBIDO",font=f(24,True),fill=azul); p.text((105,y+100),_bs(d["monto"]),font=f(55,True),fill=azul)
    y+=285
    for label,value in [("Monto de garantía acordado:",_bs(d["monto_acordado"])),("Monto recibido:",_bs(d["monto"])),("Estado:",str(d["estado"]).upper())]:
        p.text((90,y),label,font=f(21),fill="#526273"); p.text((780,y),value,font=f(21,True),fill=azul); y+=52
    p.line((65,H-120,1135,H-120),fill=dorado,width=4); p.text((W//2,H-90),"EQUISE · EDIFICIO RESIDENCIAL",font=f(21,True),fill=azul,anchor="mm")
    p.text((W//2,H-48),"¡Gracias por su pago!",font=f(20),fill="#526273",anchor="mm")
    out=io.BytesIO(); im.save(out,format="PNG"); return out.getvalue()
