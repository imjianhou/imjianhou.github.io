import test from "node:test";
import assert from "node:assert/strict";
import { isDatacenter } from "../src/index.js";

test("blocks the major clouds by ASN", () => {
  for (const asn of [16509, 396982, 15169, 8075, 14061, 24940, 199524]) {
    assert.equal(isDatacenter({ asn }), true, `AS${asn}`);
  }
});

test("asn may arrive as a string", () => {
  assert.equal(isDatacenter({ asn: "16509" }), true);
});

test("allows residential, mobile and campus ISPs", () => {
  const nets = [
    { asn: 9269, asOrganization: "Hong Kong Broadband Network Ltd" },
    { asn: 4134, asOrganization: "Chinanet" },
    { asn: 56040, asOrganization: "China Mobile Communications Corporation" },
    { asn: 16591, asOrganization: "Google Fiber Inc." },
    { asn: 13335, asOrganization: "Cloudflare, Inc." },
    { asn: 20940, asOrganization: "Akamai International B.V." },
    { asn: 54113, asOrganization: "Fastly, Inc." },
    { asn: 4538, asOrganization: "The Education University of Hong Kong" },
  ];
  for (const cf of nets) assert.equal(isDatacenter(cf), false, JSON.stringify(cf));
});

test("falls back to the organization name for unlisted ASNs", () => {
  assert.equal(isDatacenter({ asn: 99999, asOrganization: "Google Cloud" }), true);
  assert.equal(isDatacenter({ asn: 99999, asOrganization: "DigitalOcean, LLC" }), true);
  assert.equal(isDatacenter({ asn: 99999, asOrganization: "Some Colocation Provider" }), true);
  assert.equal(isDatacenter({ asn: 99999, asOrganization: "Nanyang Technological University" }), false);
  assert.equal(isDatacenter({ asn: 99999, asOrganization: "Akamai Technologies" }), false);
});

test("missing geolocation data is not a datacenter", () => {
  assert.equal(isDatacenter(null), false);
  assert.equal(isDatacenter({}), false);
});
