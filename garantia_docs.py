"""Recibo de garantía de Residencial EQUISE. Diseño compacto para compartir por WhatsApp."""
import io, os
from datetime import datetime, timedelta, timezone
from PIL import Image, ImageDraw, ImageFont
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader

_DIR=os.path.dirname(os.path.abspath(__file__))
_LOGO=os.path.join(_DIR,"assets","logo_equise_horizontal.png")
_BOLIVIA=timezone(timedelta(hours=-4))
W,H=1100,1076
NAVY="#123354"; GOLD="#C49A3A"; PALE="#EDF3F8"; TEXT="#1D344B"; MUTED="#687887"; LINE="#D8E0E6"

def _money(v):
    try: return f"Bs {float(v or 0):,.2f}"
    except (TypeError,ValueError): return "Bs 0.00"

def construir_datos_recibo_garantia(garantia, apartamento):
    g=garantia or {}; a=apartamento or {}
    recibido=float(g.get("monto_recibido") or 0)
    acordado=float(g.get("monto_acordado") or recibido)
    saldo=max(0.0,acordado-recibido)
    return {
      "numero_recibo":str(g.get("numero_recibo") or g.get("comprobante_recepcion") or f'REC-G-{int(g.get("id") or 0):06d}'),
      "fecha_emision":datetime.now(_BOLIVIA).strftime("%d/%m/%Y %H:%M"),
      "apartamento":a.get("codigo") or str(g.get("apartamento_id") or "—"),
      "inquilino":g.get("inquilino_nombre") or "—",
      "fecha_pago":str(g.get("fecha_recepcion") or "—"),
      "metodo_pago":g.get("medio_recepcion") or "—",
      "comprobante":g.get("comprobante_recepcion") or "—",
      "concepto":"Depósito de garantía de alquiler",
      "estado":g.get("estado") or "Vigente",
      "monto":recibido,"total_recibido":recibido,"monto_acordado":acordado,"saldo_pendiente":saldo,
      "estado_pago":"PAGO PARCIAL" if saldo>0.005 else "PAGADO COMPLETO",
      "recibido_por":g.get("registrado_por") or "Administración",
      "observacion":g.get("observacion") or ""
    }

def _font(size,bold=False,italic=False):
    name="DejaVuSans"
    if bold: name+="-Bold"
    elif italic: name+="-Oblique"
    candidates=[
      os.path.join(_DIR,"assets","fonts",name+".ttf"),
      "/usr/share/fonts/truetype/dejavu/"+name+".ttf"
    ]
    for p in candidates:
      try: return ImageFont.truetype(p,size)
      except Exception: pass
    return ImageFont.load_default()

def _fit(draw,text,font,max_width,min_size=17,bold=False):
    size=font
    while size>min_size and draw.textbbox((0,0),str(text),font=_font(size,bold))[2]>max_width:
      size-=1
    return _font(size,bold)

def _render(d):
    im=Image.new("RGB",(W,H),"white"); p=ImageDraw.Draw(im)
    # Cabecera diagonal institucional como en la referencia aprobada.
    p.polygon([(0,0),(W,0),(W,206),(565,206),(680,0)],fill=NAVY)
    p.polygon([(545,206),(565,206),(680,0),(660,0)],fill=GOLD)
    # Panel blanco para el logotipo original.
    if os.path.exists(_LOGO):
      logo=Image.open(_LOGO).convert("RGBA")
      logo.thumbnail((445,150),Image.Resampling.LANCZOS)
      p.rectangle((45,25,490,178),fill="white")
      im.paste(logo,(65+(410-logo.width)//2,25+(153-logo.height)//2),logo)
    p.text((760,58),"RECIBO DE PAGO",font=_font(22),fill="white")
    p.text((745,103),"GARANTÍA",font=_font(36,True),fill="white")
    p.rectangle((62,203,1039,208),fill=GOLD)

    # Número y fecha de emisión.
    p.text((62,232),"RECIBO N.º",font=_font(18),fill=MUTED)
    p.text((207,230),str(d["numero_recibo"]),font=_font(20,True),fill=NAVY)
    emission="Emisión: "+str(d["fecha_emision"])
    p.text((1038,232),emission,font=_fit(p,emission,18,340),fill=TEXT,anchor="ra")

    # Panel de apartamento, inquilino y concepto.
    p.rounded_rectangle((62,266,1039,431),radius=20,fill=PALE)
    rows=[("APARTAMENTO","apartamento"),("INQUILINO","inquilino"),("PERIODO / CONCEPTO","concepto")]
    y=291
    for label,key in rows:
      p.text((86,y),label,font=_font(20,True),fill=NAVY)
      value=str(d[key])
      p.text((347,y-2),value,font=_fit(p,value,25,650,18),fill=TEXT)
      y+=48

    # Separador y datos de recepción.
    p.line((62,453,1039,453),fill=LINE,width=2)
    details=[("FECHA DE PAGO","fecha_pago"),("MÉTODO DE PAGO","metodo_pago"),
             ("COMPROBANTE","comprobante"),("RECIBIDO POR","recibido_por"),
             ("ESTADO DE GARANTÍA","estado")]
    y=480
    for label,key in details:
      p.text((74,y),label,font=_font(20,True),fill=MUTED)
      value=str(d[key])
      p.text((502,y-2),value,font=_fit(p,value,27,520,17),fill=TEXT)
      y+=43
    p.line((62,696,1039,696),fill=LINE,width=2)

    # Monto principal en panel azul claro.
    p.rounded_rectangle((62,711,1039,843),radius=20,fill=PALE,outline=NAVY,width=2)
    p.ellipse((84,730,197,843),fill=NAVY)
    p.text((140,786),"Bs",font=_font(22,True),fill=GOLD,anchor="mm")
    p.text((218,741),"MONTO DE GARANTÍA RECIBIDO",font=_font(22,True),fill=NAVY)
    amount=_money(d["monto"])
    p.text((218,780),amount,font=_fit(p,amount,52,780,30,True),fill=NAVY)

    # Resumen financiero, incluyendo el saldo solicitado.
    p.rounded_rectangle((62,858,1039,1010),radius=18,fill=PALE)
    summary=[("Monto de garantía acordado:","monto_acordado"),
             ("Total recibido acumulado:","total_recibido"),
             ("Saldo pendiente de recibir:","saldo_pendiente")]
    y=878
    for i,(label,key) in enumerate(summary):
      p.text((84,y),label,font=_font(19),fill=TEXT)
      val=_money(d[key])
      p.text((1014,y),val,font=_font(20,True),fill=NAVY,anchor="ra")
      if i<2: p.line((80,y+31,1020,y+31),fill="#D4DDE5",width=1)
      y+=43
    status=str(d["estado_pago"])
    p.text((84,1000),status,font=_font(18,True),fill=GOLD if d["saldo_pendiente"]>0.005 else NAVY)

    # Pie institucional compacto.
    p.line((62,1023,1039,1023),fill=GOLD,width=3)
    p.text((70,1040),str(d["recibido_por"]),font=_font(17),fill=TEXT)
    p.text((550,1039),"ADMINISTRACIÓN",font=_font(19,True),fill=NAVY,anchor="mt")
    p.text((550,1064),"¡Gracias por su pago!",font=_font(20,italic=True),fill=NAVY,anchor="mm")
    p.text((1038,1040),str(d["fecha_emision"]),font=_fit(p,str(d["fecha_emision"]),17,250),fill=TEXT,anchor="ra")
    return im

def generar_recibo_garantia_png(datos):
    out=io.BytesIO(); _render(datos).save(out,format="PNG",optimize=True); return out.getvalue()

def generar_recibo_garantia_pdf(datos):
    # PDF con proporción idéntica al arte para conservar el diseño al compartir/imprimir.
    png=generar_recibo_garantia_png(datos)
    page_w,page_h=550,538
    out=io.BytesIO(); c=canvas.Canvas(out,pagesize=(page_w,page_h))
    c.drawImage(ImageReader(io.BytesIO(png)),0,0,width=page_w,height=page_h)
    c.save(); return out.getvalue()


def construir_datos_recibo_pago_garantia(garantia, pago, apartamento, total_recibido):
    """Prepara recibo individual de un abono, conservando el arte institucional."""
    g = dict(garantia or {})
    p = dict(pago or {})
    acordado = float(g.get("monto_acordado") or 0)
    total = float(total_recibido or 0)
    monto = float(p.get("monto") or 0)
    saldo = max(0.0, acordado - total)
    datos = construir_datos_recibo_garantia({
        **g,
        "monto_recibido": monto,
        "fecha_recepcion": p.get("fecha_pago"),
        "medio_recepcion": p.get("medio"),
        "comprobante_recepcion": p.get("comprobante"),
        "registrado_por": p.get("registrado_por"),
        "monto_acordado": acordado,
        "observacion": p.get("observacion"),
    }, apartamento)
    datos["numero_recibo"] = str(p.get("comprobante") or f'REC-G-{int(g.get("id") or 0):06d}-P{int(p.get("id") or 0):04d}')
    datos["monto"] = monto
    datos["total_recibido"] = total
    datos["saldo_pendiente"] = saldo
    datos["estado_pago"] = "PAGO PARCIAL" if saldo > 0.005 else "PAGADO COMPLETO"
    datos["concepto"] = "Abono a depósito de garantía de alquiler"
    return datos
