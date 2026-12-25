function Button(props) {
  return {component: 'Button', label: props.label};
}

function Field(props) {
  return {component: 'Field', label: props.label};
}

function Table(props) {
  return {component: 'Table', label: props.label};
}

function Dialog(props) {
  return {component: 'Dialog', label: props.label};
}

function Tabs(props) {
  return {component: 'Tabs', label: props.label};
}

function Nav(props) {
  return {component: 'Nav', label: props.label};
}

globalThis.FixtureDesignSystem = {Button, Field, Table, Dialog, Tabs, Nav};
