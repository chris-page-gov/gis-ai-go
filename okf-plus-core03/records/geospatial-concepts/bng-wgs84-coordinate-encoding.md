---
{
  "@context": "https://chris-page-gov.github.io/gis-ai-go/okf-plus/context.jsonld",
  "@id": "https://chris-page-gov.github.io/gis-ai-go/okf-plus/id/geospatial-concepts/bng-wgs84-coordinate-encoding",
  "@type": [
    "skos:Concept",
    "okfp:MetadataRecord"
  ],
  "type": "Concept",
  "title": "British National Grid and GeoJSON coordinate encoding",
  "description": "British National Grid projected coordinates and RFC 7946 GeoJSON longitude and latitude are different coordinate representations. Changing a label does not transform coordinates.",
  "nativeIdentifier": "bng-wgs84-coordinate-encoding",
  "sourceFamily": "geospatial-concepts",
  "resource": "https://www.rfc-editor.org/rfc/rfc7946",
  "status": "draft",
  "generated": {
    "by": "agent:openai-gpt-6-luna"
  },
  "assertionStatus": "normalised",
  "reviewStatus": "not-independently-reviewed",
  "tags": [
    "coordinate reference systems",
    "British National Grid",
    "GeoJSON",
    "coordinate encoding"
  ],
  "sources": [
    {
      "resource": "https://docs.os.uk/osngd/getting-started/os-ngd-fundamentals/coordinate-reference-systems",
      "evidenceKind": "official-reference",
      "referenceTitle": "OS NGD coordinate reference systems",
      "reviewedOn": "2026-12-03",
      "reviewMethod": "existing-source-record-reviewed"
    },
    {
      "resource": "https://www.rfc-editor.org/rfc/rfc7946",
      "evidenceKind": "official-reference",
      "referenceTitle": "IETF RFC 7946, The GeoJSON Format",
      "reviewedOn": "2026-12-03",
      "reviewMethod": "existing-source-record-reviewed"
    }
  ],
  "prov:wasDerivedFrom": [
    {
      "@id": "https://docs.os.uk/osngd/getting-started/os-ngd-fundamentals/coordinate-reference-systems"
    },
    {
      "@id": "https://www.rfc-editor.org/rfc/rfc7946"
    }
  ],
  "dcterms:conformsTo": {
    "@id": "https://chris-page-gov.github.io/gis-ai-go/okf-plus/profile/v1"
  },
  "temporal": {
    "status": "not-applicable",
    "kind": "concept-record",
    "start": null,
    "end": null,
    "sourceField": null,
    "note": "Dataset reference-period extent is not applicable to this record type."
  },
  "update": {
    "frequency": {
      "status": "not-applicable",
      "label": null,
      "iri": null,
      "sourceField": null
    },
    "releaseCatalogue": [],
    "releaseFeed": [],
    "nextRelease": null,
    "metadataModified": null,
    "releaseVersion": null
  },
  "rights": {
    "metadata": "Public metadata citation and factual normalisation. Source rights are retained.",
    "describedData": "Not established by metadata discovery. Consult source-specific terms.",
    "retrievalAuthority": "metadata-only",
    "executionAdmitted": false
  },
  "limitations": [
    "This interpretation is a draft and has not received independent human review or attestation.",
    "The source references do not establish a transformation operation, accuracy, or suitability for a particular dataset.",
    "Metadata discovery does not authorise data retrieval or execution."
  ],
  "details": {
    "scopeBoundary": "Do not relabel projected easting/northing coordinates as longitude/latitude. An explicit, suitable coordinate operation is needed to transform coordinates.",
    "topic": "coordinate reference systems",
    "mappingInterpretation": "A project-authored interpretation connecting OS guidance on British National Grid with RFC 7946 GeoJSON coordinate encoding. No identity, transformation or fitness claim is made.",
    "reviewedOn": "2026-12-03",
    "attestationStatus": "not-attested",
    "sourceCaveat": "OS NGD guidance identifies British National Grid with EPSG:27700. RFC 7946 specifies WGS 84 longitude and latitude for GeoJSON coordinates. The reference systems and coordinate orders are not interchangeable."
  },
  "skos:prefLabel": {
    "@value": "British National Grid and GeoJSON coordinate encoding",
    "@language": "en-GB"
  },
  "skos:scopeNote": {
    "@value": "Keep the source CRS, coordinate order and any transformation operation explicit. Do not infer a transformation from a label.",
    "@language": "en-GB"
  },
  "skos:relatedMatch": {
    "@id": "http://www.opengis.net/def/crs/EPSG/0/27700"
  },
  "skos:related": [
    {
      "@id": "https://chris-page-gov.github.io/gis-ai-go/okf-plus/id/geospatial-concepts/british-national-grid"
    },
    {
      "@id": "https://chris-page-gov.github.io/gis-ai-go/okf-plus/id/geospatial-concepts/axis-order"
    }
  ],
  "okfp:machineImported": false
}
---

# British National Grid and GeoJSON coordinate encoding

This draft interpretation keeps projected British National Grid coordinates distinct from the longitude and latitude coordinates specified for GeoJSON by RFC 7946. A CRS label change does not transform coordinates. No transformation method or dataset suitability is asserted.

[OS NGD coordinate reference systems](https://docs.os.uk/osngd/getting-started/os-ngd-fundamentals/coordinate-reference-systems) · [IETF RFC 7946](https://www.rfc-editor.org/rfc/rfc7946).

Related records: [British National Grid](https://github.com/chris-page-gov/gis-ai-go/blob/1e1b9a48ac68d1a17cd6e17103a1e1a1ee711949/okf-plus/records/geospatial-concepts/british-national-grid.md) and [coordinate axis order](https://github.com/chris-page-gov/gis-ai-go/blob/1e1b9a48ac68d1a17cd6e17103a1e1a1ee711949/okf-plus/records/geospatial-concepts/axis-order.md).
