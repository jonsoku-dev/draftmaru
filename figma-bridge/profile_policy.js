function matchesProfileFact(conditions, values) {
  return Object.entries(conditions).every(([field, allowed]) => allowed.includes(values[field]));
}

function evaluateProfileCapabilities(policy, context, declared, resolved) {
  const values = { ...context, plan: declared.plan, seat: declared.seat, resolved };
  const facts = {};
  for (const [id, conditions] of Object.entries(policy.facts)) {
    facts[id] = matchesProfileFact(conditions, values);
  }
  const capabilities = {};
  for (const [id, alternatives] of Object.entries(policy.capabilities)) {
    capabilities[id] = alternatives.some(required => required.every(fact => facts[fact] === true));
  }
  return capabilities;
}

function profileOperationNeedsAdmission(policy, operation) {
  return policy.refreshBeforeDispatch.includes(policy.operations[operation]);
}
