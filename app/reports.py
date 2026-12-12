from io import BytesIO
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfbase import pdfmetrics

NAVY=colors.HexColor('#132331'); TEAL=colors.HexColor('#1d8b79'); MUTED=colors.HexColor('#687b88')

def build_pdf(result: dict, valuation_id: str) -> bytes:
    buffer=BytesIO()
    doc=SimpleDocTemplate(buffer,pagesize=A4,rightMargin=18*mm,leftMargin=18*mm,topMargin=16*mm,bottomMargin=16*mm)
    styles=getSampleStyleSheet()
    styles.add(ParagraphStyle(name='FVTitle',parent=styles['Title'],textColor=NAVY,fontName='Helvetica-Bold',fontSize=24,leading=28,spaceAfter=5))
    styles.add(ParagraphStyle(name='FVSub',parent=styles['Normal'],textColor=MUTED,fontSize=9,leading=13))
    styles.add(ParagraphStyle(name='FVSection',parent=styles['Heading2'],textColor=NAVY,fontSize=12,leading=16,spaceBefore=12,spaceAfter=6))
    styles.add(ParagraphStyle(name='FVPrice',parent=styles['Heading1'],textColor=TEAL,fontSize=26,leading=30))
    story=[Paragraph('FAIR VALUE',styles['FVTitle']),Paragraph('Rapport d’évaluation automobile · '+valuation_id,styles['FVSub']),Spacer(1,8*mm)]
    v=result['vehicle']; p=result['pricing']; loc=result['location']
    story += [Paragraph(f"{v['make']} {v['model']} {v.get('trim') or ''}",styles['Heading1']),Paragraph(f"{v['year']} · {v.get('engine') or ''} · {loc['country']} · {v['mileage_km']:,} km".replace(',',' '),styles['FVSub']),Spacer(1,6*mm)]
    price='Non disponible'
    if p.get('fair_price_local') is not None:
        price=f"{p['fair_price_local']:,.0f} {loc['currency_code']}".replace(',',' ')
    else: price=f"{p['fair_price_usd']:,.0f} USD".replace(',',' ')
    story += [Paragraph('FAIR PRICE ESTIMÉ',styles['FVSub']),Paragraph(price,styles['FVPrice']),Paragraph(f"Fourchette : {p['low_local']:,.0f} – {p['high_local']:,.0f} {loc['currency_code']}".replace(',',' ') if p.get('low_local') is not None else f"Fourchette USD : {p['low_usd']:,.0f} – {p['high_usd']:,.0f}",styles['FVSub']),Spacer(1,5*mm)]
    story.append(Paragraph('Détail de la valorisation',styles['FVSection']))
    b=result['breakdown']
    rows=[['Élément','Valeur'],['Prix de référence (MSRP)',f"{b['reference_msrp_usd']:,.0f} USD"],['Âge du véhicule',f"{b['age_years']} ans"],['Facteur de dépréciation',f"{b['depreciation_factor']*100:.1f} %"],['Ajustement kilométrique',f"{b['mileage_adjustment_usd']:,.0f} USD"],['Facteur marché',f"{b['market_factor']:.3f}"],['Ventes comparables vérifiées',str(b.get('comparable_count',0))],['Médiane comparables (USD)',f"{b['comparable_median_usd']:,.0f} USD" if b.get('comparable_median_usd') is not None else 'Non disponible'],['Réparations estimées',f"{b['estimated_repairs_usd']:,.0f} USD"],['Confiance des données',f"{result['confidence']['score']}/100 · {result['confidence']['label']}"]]
    table=Table(rows,colWidths=[100*mm,65*mm],repeatRows=1)
    table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),NAVY),('TEXTCOLOR',(0,0),(-1,0),colors.white),('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('FONTSIZE',(0,0),(-1,-1),9),('GRID',(0,0),(-1,-1),.3,colors.HexColor('#dbe3e8')),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#f4f7f8')]),('VALIGN',(0,0),(-1,-1),'MIDDLE'),('LEFTPADDING',(0,0),(-1,-1),7),('RIGHTPADDING',(0,0),(-1,-1),7),('TOPPADDING',(0,0),(-1,-1),6),('BOTTOMPADDING',(0,0),(-1,-1),6)]))
    story.append(table)
    story.append(Paragraph('Ajustements liés à l’état déclaré',styles['FVSection']))
    adj_rows=[['Facteur','Impact USD']]
    adj_rows += [[a['label'],f"{a['amount_usd']:,.0f}".replace(',',' ')] for a in b['adjustments']]
    adj=Table(adj_rows,colWidths=[120*mm,45*mm],repeatRows=1)
    adj.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),NAVY),('TEXTCOLOR',(0,0),(-1,0),colors.white),('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('FONTSIZE',(0,0),(-1,-1),8),('GRID',(0,0),(-1,-1),.3,colors.HexColor('#dbe3e8')),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#f4f7f8')]),('LEFTPADDING',(0,0),(-1,-1),7),('TOPPADDING',(0,0),(-1,-1),5),('BOTTOMPADDING',(0,0),(-1,-1),5)]))
    story.append(adj)
    story.append(Paragraph('Avertissements et limites',styles['FVSection']))
    for warning in result.get('warnings',[]): story.append(Paragraph('• '+warning,styles['FVSub']))
    story += [Spacer(1,4*mm),Paragraph('Ce document est une estimation algorithmique indicative, non une expertise réglementaire, une offre d’achat ou une garantie de prix. Les données de référence, facteurs pays et taux de change doivent être validés avant tout usage commercial. Une inspection physique et des comparables de ventes locales sont nécessaires pour une cotation fiable.',styles['FVSub']),Spacer(1,5*mm),Paragraph('FAIR VALUE · Rapport généré localement · '+result.get('created_at',''),styles['FVSub'])]
    doc.build(story)
    return buffer.getvalue()
