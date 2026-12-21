import test from 'node:test';
import assert from 'node:assert/strict';
import { intakeWindowOpen, withIntakeClock } from '../src/api/competitionIntake.mjs';
import { competitionHero } from '../src/api/competitionHero.mjs';
const start = Date.parse('2026-12-01T00:00:00Z');
const end = start + 86400000;
const received = 100000;
const fixture = (status, enabled) => withIntakeClock({ configured: true, synthetic: true, configuration: { slug: 'distant-teacher', status, timezone: 'Asia/Yekaterinburg', applications_enabled: enabled, applications_open_at: new Date(start).toISOString(), applications_close_at: new Date(end).toISOString(), evaluated_at: new Date(start).toISOString() } }, received);
test('all stages, strict switch, inclusive start, exclusive end, server anchored clock', () => {
  for (const stage of ['draft','registration','review','final','closed','archived']) {
    for (const enabled of [true,false,undefined,1,'true']) {
      for (const delta of [0,1,end-start-1,end-start]) {
        const snap = fixture(stage,enabled), now = received+delta;
        const expected = enabled === true && ['registration','review'].includes(stage) && delta < end-start;
        assert.equal(intakeWindowOpen(snap.configuration,now),expected);
        assert.equal(competitionHero(snap,now).open,expected);
      }
    }
  }
});
test('missing server clock fails closed', () => { const snap = fixture('registration',true); delete snap.configuration.evaluated_at; assert.equal(intakeWindowOpen(snap.configuration,received),false); });
