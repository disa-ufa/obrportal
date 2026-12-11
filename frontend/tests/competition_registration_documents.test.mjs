import test from 'node:test';
import assert from 'node:assert/strict';
import {registrationDocument} from '../src/utils/competitionRegistrationDocuments.js';
const rules={rules_reference:'rules-test',rules_sha256:'a'.repeat(64),rules_text:'ТЕСТОВЫЙ ДОКУМЕНТ. Не является утверждённым положением.'};
test('absent and incomplete documents are unavailable independently',()=>{
 assert.equal(registrationDocument(null,'rules'),null);
 assert.equal(registrationDocument(rules,'consent'),null);
 assert.ok(registrationDocument(rules,'rules'));
 for(const change of [{rules_reference:''},{rules_sha256:'invalid'},{rules_text:'  '},{rules_text:'bad\0text'}])assert.equal(registrationDocument({...rules,...change},'rules'),null);
});
test('identity follows the edition, digest and optional API version',()=>{
 const first=registrationDocument(rules,'rules');
 assert.notEqual(first.identity,registrationDocument({...rules,rules_reference:'rules-next'},'rules').identity);
 assert.notEqual(first.identity,registrationDocument({...rules,rules_sha256:'b'.repeat(64)},'rules').identity);
 assert.notEqual(first.identity,registrationDocument({...rules,rules_version:'ТЕСТ-2'},'rules').identity);
});
test('API version is optional and HTML-looking content remains plain data',()=>{
 assert.equal(registrationDocument(rules,'rules').version,null);
 const doc=registrationDocument({...rules,rules_version:'ТЕСТ-1',rules_text:'<img src=x onerror=alert(1)>'},'rules');
 assert.equal(doc.version,'ТЕСТ-1');assert.equal(doc.text,'<img src=x onerror=alert(1)>');
 assert.equal(registrationDocument(rules,'unknown'),null);
});
