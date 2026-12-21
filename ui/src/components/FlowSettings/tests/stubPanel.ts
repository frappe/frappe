import { defineComponent, h, inject, ref } from "vue";
import { FLOW_SETTINGS_DIRTY } from "../host";

/** The unsaved edits every stand-in panel reports. */
export const edits = ref(false);

export const stub = (name: string) =>
  defineComponent({
    props: { title: String, spec: Object, description: String },
    setup(props) {
      inject(FLOW_SETTINGS_DIRTY, null)?.(edits);
      return () => h("section", { "data-panel": name }, props.title || props.spec?.label);
    },
  });
