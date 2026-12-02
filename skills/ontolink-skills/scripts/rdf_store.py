"""Small named-node RDF/XML store. Not a general RDF parser or OWL reasoner."""
from pathlib import Path
import xml.etree.ElementTree as ET

RDF = 'http://www.w3.org/1999/02/22-rdf-syntax-ns#'
OWL = 'http://www.w3.org/2002/07/owl#'
O = 'urn:ontolink:'
XSD = 'http://www.w3.org/2001/XMLSchema#'
TYPE = RDF + 'type'
ET.register_namespace('rdf', RDF)
ET.register_namespace('ol', O)


class Store:
    """Triple set with incrementally maintained indexes.

    Lookups by (subject, predicate), by (predicate, object) and by subject are
    O(1) instead of a scan of every triple, which keeps validation linear on
    graphs with thousands of tasks. Assigning ``store.triples`` rebuilds the
    indexes, so existing callers that filter and reassign remain correct.
    """

    def __init__(self):
        self._reset(set())

    def _reset(self, triples):
        self.version = getattr(self, 'version', 0) + 1  # bumps on every change
        self._triples = set(triples)
        self._sp, self._po, self._s = {}, {}, {}
        for triple in self._triples:
            self._index(triple)

    def _index(self, triple):
        s, p, v, r = triple
        self._sp.setdefault((s, p), set()).add(triple)
        self._po.setdefault((p, v, r), set()).add(s)
        self._s.setdefault(s, set()).add(triple)

    def _unindex(self, triple):
        s, p, v, r = triple
        for table, key, item in ((self._sp, (s, p), triple), (self._po, (p, v, r), s),
                                 (self._s, s, triple)):
            bucket = table.get(key)
            if bucket is not None:
                bucket.discard(item)
                if not bucket:
                    del table[key]

    def __deepcopy__(self, memo):
        clone = type(self)()
        clone._reset(self._triples)
        return clone

    @property
    def triples(self):
        return self._triples

    @triples.setter
    def triples(self, value):
        self._reset(value)

    def add(self, subject, predicate, value, resource=False):
        triple = (subject, predicate, str(value), bool(resource))
        if triple not in self._triples:
            self._triples.add(triple)
            self._index(triple)
            self.version += 1

    def remove(self, subject, predicate):
        for triple in list(self._sp.get((subject, predicate), ())):
            self._triples.discard(triple)
            self._unindex(triple)
            self.version += 1

    def set(self, subject, predicate, value, resource=False):
        self.remove(subject, predicate)
        self.add(subject, predicate, value, resource)

    def about(self, subject):
        """All triples whose subject is ``subject``."""
        return set(self._s.get(subject, ()))

    def referrers(self, predicate, value):
        """Subjects linking to resource ``value`` through ``predicate``."""
        return set(self._po.get((predicate, value, True), ()))

    def values(self, subject, predicate):
        return sorted(t[2] for t in self._sp.get((subject, predicate), ()))

    def one(self, subject, predicate, default=None):
        values = self.values(subject, predicate)
        if len(values) > 1:
            raise ValueError(f'Multiple values for {predicate} on {subject}')
        return values[0] if values else default

    def typed(self, kind):
        return sorted(self._po.get((TYPE, O + kind, True), ()))

    def has_type(self, subject, kind):
        return (subject, TYPE, O + kind, True) in self._triples

    def subjects(self):
        return set(self._s)

    @classmethod
    def read(cls, path):
        raw = Path(path).read_bytes()
        if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
            raise ValueError('DTD and entity declarations are unsupported')
        root = ET.fromstring(raw)
        if root.tag != '{' + RDF + '}RDF':
            raise ValueError('Expected named-node RDF/XML')
        if root.attrib:
            raise ValueError('Root attributes such as xml:base are unsupported')
        graph = cls()
        for node in root:
            if set(node.attrib) != {'{' + RDF + '}about'}:
                raise ValueError('Every node needs an absolute rdf:about; blank nodes are unsupported')
            subject = node.attrib['{' + RDF + '}about']
            if ':' not in subject:
                raise ValueError('Relative subjects are unsupported')
            if node.tag != '{' + RDF + '}Description':
                ns, local = node.tag[1:].split('}', 1)
                graph.add(subject, TYPE, ns + local, True)
            for prop in node:
                ns, local = prop.tag[1:].split('}', 1)
                if len(prop):
                    raise ValueError('Nested/anonymous RDF/XML nodes are unsupported')
                resource = prop.attrib.get('{' + RDF + '}resource')
                if resource is not None:
                    if set(prop.attrib) != {'{' + RDF + '}resource'} or ':' not in resource:
                        raise ValueError('Invalid resource property')
                    graph.add(subject, ns + local, resource, True)
                else:
                    if set(prop.attrib) - {'{' + RDF + '}datatype', '{http://www.w3.org/XML/1998/namespace}lang'}:
                        raise ValueError('Unsupported RDF/XML property attributes')
                    graph.add(subject, ns + local, prop.text or '')
        return graph

    def write(self, path):
        root = ET.Element('{' + RDF + '}RDF')
        for subject in sorted(self.subjects()):
            triples = sorted(self._s[subject])
            types = [t for t in triples if t[1] == TYPE and t[3] and t[2].startswith(O)]
            typed = len(types) == 1
            tag = '{' + O + '}' + types[0][2][len(O):] if typed else '{' + RDF + '}Description'
            node = ET.SubElement(root, tag, {'{' + RDF + '}about': subject})
            for _, predicate, value, resource in triples:
                if typed and predicate == TYPE and resource and value == types[0][2]:
                    continue
                if predicate.startswith(O):
                    tag = '{' + O + '}' + predicate[len(O):]
                elif predicate.startswith(RDF):
                    tag = '{' + RDF + '}' + predicate[len(RDF):]
                else:
                    raise ValueError('State writer only supports the project and RDF vocabularies')
                prop = ET.SubElement(node, tag)
                if resource:
                    prop.set('{' + RDF + '}resource', value)
                else:
                    local = predicate[len(O):] if predicate.startswith(O) else ''
                    # RDF 1.1 plain text is already xsd:string; preserve non-string types.
                    dtype = {'revision': 'integer', 'order': 'integer', 'weight': 'decimal', 'value': 'decimal', 'calibrated': 'boolean', 'blocking': 'boolean', 'createdAt': 'dateTime'}.get(local)
                    if dtype:
                        prop.set('{' + RDF + '}datatype', XSD + dtype)
                    prop.text = value
        ET.indent(root)
        ET.ElementTree(root).write(path, encoding='utf-8', xml_declaration=True)
