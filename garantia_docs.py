"""Generación exclusiva de comprobantes de garantía de Residencial EQUISE."""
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
_AZUL=colors.HexColor("#102F50")
_DORADO=colors.HexColor("#C99A3B")
_CLARO=colors.HexColor("#EDF3F8")
_GRIS=colors.HexColor("#526273")
_ZONA_BOLIVIA=timezone(timedelta(hours=-4))

def _bs(v):
    try: return f"Bs {float(v or 0):,.2f}"
    except (TypeError,ValueError): return "Bs 0.00"

def construir_datos_recibo_garantia(garantia, apartamento):
    g=garantia or {}; a=apartamento or {}
    recibido=float(g.get("monto_recibido") or 0)
    acordado=float(g.get("monto_alquiler_referencia") or recibido)
    saldo=max(0.0,acordado-recibido)
    estado_pago="PAGO PARCIAL" if saldo>0.005 else "PAGADO COMPLETO"
    return {
        "numero_recibo":str(g.get("numero_recibo") or g.get("comprobante_recepcion") or f'REC-G-{int(g.get("id") or 0):06d}'),
        "fecha_emision":datetime.now(_ZONA_BOLIVIA).strftime("%d/%m/%Y %H:%M"),
        "apartamento":a.get("codigo") or str(g.get("apartamento_id") or "—"),
        "inquilino":g.get("inquilino_nombre") or "—",
        "fecha_pago":str(g.get("fecha_recepcion") or "—"),
        "metodo_pago":g.get("medio_recepcion") or "—",
        "comprobante":g.get("comprobante_recepcion") or "—",
        "concepto":"Depósito de garantía de alquiler",
        "estado":g.get("estado") or "Vigente",
        "monto":recibido,"monto_acordado":acordado,"saldo_pendiente":saldo,
        "estado_pago":estado_pago,
        "recibido_por":g.get("registrado_por") or "—",
        "observacion":g.get("observacion") or ""
    }

def generar_recibo_garantia_pdf(d):
    out=io.BytesIO(); c=canvas.Canvas(out,pagesize=A5); w,h=A5; m=12*mm
    # Cabecera compacta: logo y banda institucional.
    c.setFillColor(_AZUL); c.rect(0,h-32*mm,w,32*mm,fill=1,stroke=0)
    if os.path.exists(_LOGO):
        try: c.drawImage(ImageReader(_LOGO),m,h-27*mm,width=66*mm,height=21*mm,preserveAspectRatio=True,mask="auto")
        except Exception: pass
    c.setFillColor(_DORADO); c.rect(0,h-33*mm,w,1.2*mm,fill=1,stroke=0)
    c.setFillColor(colors.white); c.setFont("Helvetica-Bold",9)
    c.drawRightString(w-m,h-13*mm,"RECIBO DE PAGO")
    c.setFont("Helvetica-Bold",14); c.drawRightString(w-m,h-21*mm,"GARANTÍA")

    # Número y emisión.
    y=h-40*mm
    c.setFillColor(_GRIS); c.setFont("Helvetica-Bold",7.5); c.drawString(m,y,"RECIBO N.º")
    c.setFillColor(_AZUL); c.setFont("Helvetica-Bold",8.5); c.drawString(m+22*mm,y,d["numero_recibo"])
    c.setFillColor(_GRIS); c.setFont("Helvetica",7); c.drawRightString(w-m,y,"Emisión: "+d["fecha_emision"])

    # Datos principales: panel sin espacio vacío debajo.
    top=y-4*mm; bottom=top-23*mm
    c.setFillColor(_CLARO); c.roundRect(m,bottom,w-2*m,23*mm,2.5*mm,fill=1,stroke=0)
    yy=top-5.5*mm
    for label,key in [("APARTAMENTO","apartamento"),("INQUILINO","inquilino"),("PERIODO / CONCEPTO","concepto")]:
        c.setFillColor(_AZUL); c.setFont("Helvetica-Bold",7)
        c.drawString(m+4*mm,yy,label)
        c.setFillColor(colors.HexColor("#263746")); c.setFont("Helvetica",7.8)
        c.drawString(m+39*mm,yy,str(d[key])[:58]); yy-=7*mm

    # Detalle de recepción compacto.
    y=bottom-7*mm
    for label,key in [("FECHA DE PAGO","fecha_pago"),("MÉTODO DE PAGO","metodo_pago"),
                      ("COMPROBANTE","comprobante"),("RECIBIDO POR","recibido_por"),
                      ("ESTADO DE GARANTÍA","estado")]:
        c.setFillColor(_GRIS); c.setFont("Helvetica-Bold",7)
        c.drawString(m+2*mm,y,label)
        c.setFillColor(colors.HexColor("#263746")); c.setFont("Helvetica",7.8)
        c.drawString(m+55*mm,y,str(d[key])[:55]); y-=6*mm

    # Monto recibido.
    y-=2*mm
    box_bottom=y-19*mm
    c.setFillColor(_CLARO); c.setStrokeColor(_AZUL); c.setLineWidth(0.8)
    c.roundRect(m,box_bottom,w-2*m,22*mm,2.5*mm,fill=1,stroke=1)
    c.setFillColor(_AZUL); c.setFont("Helvetica-Bold",7.5)
    c.drawString(m+5*mm,y-5*mm,"MONTO DE GARANTÍA RECIBIDO")
    c.setFont("Helvetica-Bold",19); c.drawString(m+5*mm,y-14*mm,_bs(d["monto"]))

    # Resumen acordado, recibido y saldo pendiente.
    y=box_bottom-6*mm
    resumen=[("Monto de garantía acordado:",_bs(d["monto_acordado"])),
             ("Monto recibido:",_bs(d["monto"])),
             ("Saldo pendiente de recibir:",_bs(d["saldo_pendiente"]))]
    for label,value in resumen:
        c.setFillColor(_GRIS); c.setFont("Helvetica",7.2); c.drawString(m+3*mm,y,label)
        c.setFillColor(_AZUL); c.setFont("Helvetica-Bold",7.5); c.drawRightString(w-m-3*mm,y,value)
        y-=5.2*mm
    c.setFillColor(_DORADO); c.setFont("Helvetica-Bold",7.5)
    c.drawString(m+3*mm,y-1*mm,d["estado_pago"])

    # Observación opcional, solo si existe.
    if d.get("observacion"):
        y-=6*mm
        c.setFillColor(_GRIS); c.setFont("Helvetica-Bold",6.8); c.drawString(m+3*mm,y,"OBSERVACIÓN:")
        c.setFillColor(colors.black); c.setFont("Helvetica",6.8)
        c.drawString(m+25*mm,y,str(d["observacion"])[:90])

    # Pie institucional fijo, cercano al contenido.
    c.setStrokeColor(_DORADO); c.line(m,13*mm,w-m,13*mm)
    c.setFillColor(_AZUL); c.setFont("Helvetica-Bold",7.5)
    c.drawCentredString(w/2,9*mm,"EQUISE · EDIFICIO RESIDENCIAL")
    c.setFont("Helvetica-Oblique",7.2); c.drawCentredString(w/2,5*mm,"¡Gracias por su pago!")
    c.save(); return out.getvalue()

def generar_recibo_garantia_png(d):
    W,H=1200,1697; im=Image.new("RGB",(W,H),"white"); p=ImageDraw.Draw(im)
    azul="#102F50"; dorado="#C99A3B"; claro="#EDF3F8"
    def f(sz,bold=False):
        paths=[os.path.join(_DIR,"assets","fonts","DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"),
               "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
        for path in paths:
            try:return ImageFont.truetype(path,sz)
            except Exception:pass
        return ImageFont.load_default()
    p.rectangle((0,0,W,220),fill=azul)
    if os.path.exists(_LOGO):
        logo=Image.open(_LOGO).convert("RGB"); logo.thumbnail((550,165)); im.paste(logo,(55,25))
    p.rectangle((0,218,W,230),fill=dorado)
    p.text((785,60),"RECIBO DE PAGO",font=f(27,True),fill="white")
    p.text((785,110),"GARANTÍA",font=f(40,True),fill="white")
    p.text((65,265),f'RECIBO N.º  {d["numero_recibo"]}',font=f(22,True),fill=azul)
    p.text((700,270),"Emisión: "+d["fecha_emision"],font=f(17),fill="#526273")
    y=320; p.rounded_rectangle((65,y,1135,y+195),radius=22,fill=claro)
    for label,key in [("APARTAMENTO","apartamento"),("INQUILINO","inquilino"),("PERIODO / CONCEPTO","concepto")]:
        p.text((90,y+22),label,font=f(18,True),fill=azul)
        p.text((390,y+22),str(d[key])[:55],font=f(20),fill="#263746"); y+=58
    y=545
    for label,key in [("FECHA DE PAGO","fecha_pago"),("MÉTODO DE PAGO","metodo_pago"),
                      ("COMPROBANTE","comprobante"),("RECIBIDO POR","recibido_por"),
                      ("ESTADO DE GARANTÍA","estado")]:
        p.text((85,y),label,font=f(18,True),fill="#526273")
        p.text((490,y),str(d[key])[:50],font=f(20),fill="#263746"); y+=55
    y+=12
    p.rounded_rectangle((65,y,1135,y+205),radius=22,fill=claro,outline=azul,width=4)
    p.text((100,y+30),"MONTO DE GARANTÍA RECIBIDO",font=f(22,True),fill=azul)
    p.text((100,y+95),_bs(d["monto"]),font=f(48,True),fill=azul)
    y+=235
    for label,value in [("Monto de garantía acordado:",_bs(d["monto_acordado"])),
                        ("Monto recibido:",_bs(d["monto"])),
                        ("Saldo pendiente de recibir:",_bs(d["saldo_pendiente"]))]:
        p.text((90,y),label,font=f(19),fill="#526273")
        p.text((770,y),value,font=f(19,True),fill=azul); y+=48
    p.text((90,y+4),d["estado_pago"],font=f(18,True),fill=dorado)
    if d.get("observacion"):
        p.text((90,y+48),"OBSERVACIÓN: "+str(d["observacion"])[:90],font=f(16),fill="#526273")
    p.line((65,H-100,1135,H-100),fill=dorado,width=4)
    p.text((W//2,H-72),"EQUISE · EDIFICIO RESIDENCIAL",font=f(19,True),fill=azul,anchor="mm")
    p.text((W//2,H-35),"¡Gracias por su pago!",font=f(18),fill="#526273",anchor="mm")
    out=io.BytesIO(); im.save(out,format="PNG"); return out.getvalue()
