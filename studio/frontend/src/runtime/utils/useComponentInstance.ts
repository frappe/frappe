import { getCurrentInstance, ref, watch } from "vue"
import Block from "@/runtime/utils/block"
import { customVueComponentsRegistry } from "@/runtime/utils/customVueComponents"
import useComponentStore from "@/runtime/stores/componentStore"

async function resolveComponent(component: any) {
	if (!component) return {}
	if (typeof component.__asyncLoader !== "function") return component
	if (typeof component.__asyncResolved === "object") return component.__asyncResolved
	const resolved = await component.__asyncLoader()
	return resolved.default || resolved
}

export default function useComponentInstance(blockGetter: () => Block | undefined) {
	const registeredComponents = getCurrentInstance()?.appContext.components ?? {}
	const componentInstance = ref<any>({})
	const componentStore = useComponentStore()
	watch(
		// a Studio Component's emits change when its script loads or changes
		() => {
			const block = blockGetter()
			return [
				block?.componentName,
				block?.isStudioComponent && componentStore.getComponentScript(block.componentName),
			]
		},
		async () => {
			const block = blockGetter()
			componentInstance.value = {}
			if (!block?.componentName) return
			if (block.isStudioComponent) {
				componentInstance.value = { emits: componentStore.getComponentEmits(block.componentName) }
				return
			}
			if (block?.isCustomVueComponent) {
				const asyncComponent =
					registeredComponents[block.componentName] || customVueComponentsRegistry.value[block.componentName]
				if (!asyncComponent) return
				componentInstance.value = await resolveComponent(asyncComponent)
			} else {
				const component = registeredComponents[block.componentName]
				componentInstance.value = await resolveComponent(component)
			}
		},
		{ immediate: true },
	)
	return componentInstance
}
