/** Human readable labels for the configured catalog endpoint protocols. */

export const endpointProtocolLabel = protocol => ({
    sru: 'SRU',
    sparql: 'SPARQL',
    'z3950-intermarc': 'Z39.50 · INTERMARC',
    'z3950-unimarc': 'Z39.50 · UNIMARC'
}[protocol] || protocol);
