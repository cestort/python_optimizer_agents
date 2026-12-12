import xml.sax
from lxml import etree

# ruleid: xml-entidades-externas
p1 = etree.XMLParser(load_dtd=True, resolve_entities=True)

# ruleid: xml-entidades-externas
p2 = etree.XMLParser(no_network=False)

# ruleid: xml-entidades-externas
lector.setFeature(xml.sax.handler.feature_external_ges, True)

# ok: xml-entidades-externas
p3 = etree.XMLParser(resolve_entities=False, no_network=True)

# ok: xml-entidades-externas
lector.setFeature(xml.sax.handler.feature_external_ges, False)
