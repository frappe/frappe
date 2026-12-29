import { stringifyQuery, type LocationQuery, type RouteLocation } from "vue-router"

export type IslandRoute = {
	route?: string[]
	query?: LocationQuery
}

export function toIslandRoute({ path, query }: Pick<RouteLocation, "path" | "query">) {
	return { route: path.split("/").filter(Boolean).map(decodeURIComponent), query }
}

export function islandPath({ route = [], query = {} }: IslandRoute): string {
	const search = stringifyQuery(query)
	return `/${route.map(encodeURIComponent).join("/")}${search ? `?${search}` : ""}`
}
