import { parse, parseExpressionAt } from "acorn"
import type { Expression, Node, Super } from "acorn"
import { LRUCache } from "@/runtime/utils/cache"
import { DYNAMIC_EXPRESSION_CONTENT_REGEX } from "@/runtime/utils/constants"
import { isRef, unref } from "vue"

const fnCache = new LRUCache<boolean>(20)
export function isFunctionExpression(code: string): boolean {
	const trimmed = code.trimStart()
	if (
		!trimmed.startsWith("(") &&
		!trimmed.startsWith("function") &&
		!trimmed.startsWith("async") &&
		!code.includes("=>")
	) {
		return false
	}

	const cached = fnCache.get(code)
	if (cached !== undefined) return cached

	try {
		const ast = parse(code, { ecmaVersion: "latest", sourceType: "module" })
		if (ast.body.length === 1) {
			const node = ast.body[0]
			if (node.type === "ExpressionStatement") {
				const result =
					node.expression.type === "ArrowFunctionExpression" ||
					node.expression.type === "FunctionExpression"
				fnCache.set(code, result)
				return result
			}
		}
		fnCache.set(code, false)
		return false
	} catch {
		// anonymous `function(x) {}` doesn't parse as a program statement,
		// try parsing as an expression
		try {
			const expr = parseExpressionAt(code, 0, { ecmaVersion: "latest" })
			const result =
				expr.type === "ArrowFunctionExpression" ||
				expr.type === "FunctionExpression"
			fnCache.set(code, result)
			return result
		} catch {
			fnCache.set(code, false)
			return false
		}
	}
}

interface MemberExpressionNode extends Node {
	type: "MemberExpression"
	object: Node
	property: Node
	computed: boolean
	optional: boolean
}

const optionalChainingCache = new LRUCache<string>(20)
export function toOptionalChaining(expression: string): string {
	if (!expression.includes(".")) return expression

	const cached = optionalChainingCache.get(expression)
	if (cached !== undefined) return cached

	try {
		const ast = parse(expression, { ecmaVersion: "latest", sourceType: "module" })
		// Collect all dot positions that need to become ?.
		const dotPositions: number[] = []
		walkAST(ast, (node: Node) => {
			if (
				node.type === "MemberExpression" &&
				!(node as MemberExpressionNode).computed &&
				!(node as MemberExpressionNode).optional
			) {
				const memberNode = node as MemberExpressionNode
				// The dot is between object.end and property.start
				const dotIndex = expression.indexOf(".", memberNode.object.end!)
				if (dotIndex !== -1 && dotIndex < memberNode.property.start!) {
					dotPositions.push(dotIndex)
				}
			}
		})

		// Sort positions in reverse order to avoid index shifting during replacement
		dotPositions.sort((a, b) => b - a)

		let result = expression
		for (const pos of dotPositions) {
			result = result.slice(0, pos) + "?." + result.slice(pos + 1)
		}
		optionalChainingCache.set(expression, result)
		return result
	} catch {
		return expression
	}
}

const VALID_IDENTIFIER = /^[\p{ID_Start}_$][\p{ID_Continue}$]*$/u

// gives a path that is valid JavaScript and that getPathParts reads back, such as `rows[0]["full name"]`
export function getMemberPath(path: string, key: string): string {
	if (isArrayIndex(key)) return `${path}[${key}]`
	return VALID_IDENTIFIER.test(key) ? `${path}.${key}` : `${path}[${JSON.stringify(key)}]`
}

// `obj[01]` is a syntax error in strict code, and `obj[99999999999999999]` reads a different key
// because the number loses digits, so these keys get quotes
function isArrayIndex(key: string): boolean {
	return /^(0|[1-9]\d*)$/.test(key) && Number.isSafeInteger(Number(key))
}

const pathPartsCache = new LRUCache<string[] | null>(100)
// `form["postal-code"]` and `rows[0].name` give ["form", "postal-code"] and ["rows", "0", "name"];
// anything that is not a chain of keys on a name gives null
export function getPathParts(path: string): string[] | null {
	const cached = pathPartsCache.get(path)
	if (cached !== undefined) return cached

	let parts: string[] | null = null
	try {
		const expression = parseExpressionAt(path, 0, { ecmaVersion: "latest" })
		if (!path.slice(expression.end).trim()) parts = getMemberKeys(expression)
	} catch {}
	pathPartsCache.set(path, parts)
	return parts
}

function getMemberKeys(node: Expression | Super): string[] | null {
	if (node.type === "Identifier") return [node.name]
	if (node.type === "ChainExpression") return getMemberKeys(node.expression)
	if (node.type !== "MemberExpression") return null
	const { property } = node
	const key =
		!node.computed && property.type === "Identifier"
			? property.name
			: property.type === "Literal" && ["string", "number"].includes(typeof property.value)
				? String(property.value)
				: null
	const objectKeys = getMemberKeys(node.object)
	return key !== null && objectKeys ? [...objectKeys, key] : null
}

// Describe a reactive binding's kind for display ("function" | "computed" | "ref" | typeof).
// A computed is a ref too, so isRef alone can't tell them apart; its internal `.effect` does.
export function getBindingType(binding: unknown): string {
	const unwrapped = unref(binding)
	if (typeof unwrapped === "function") return "function"
	if (isRef(binding)) return (binding as { effect?: unknown }).effect ? "computed" : "ref"
	return typeof unwrapped
}

// Validate the contents of every {{ ... }} in a value and return the first problem, or null if all parse
export function getExpressionError(value: string): string | null {
	const unmatchedBraces = value.replace(DYNAMIC_EXPRESSION_CONTENT_REGEX, "")
	if (unmatchedBraces.includes("{{")) return "Missing closing '}}'"
	if (unmatchedBraces.includes("}}")) return "Missing opening '{{'"

	for (const match of value.matchAll(DYNAMIC_EXPRESSION_CONTENT_REGEX)) {
		const expression = match[1].trim()
		if (!expression) return "Expression cannot be empty"

		try {
			const parsed = parseExpressionAt(expression, 0, { ecmaVersion: "latest" })
			const trailing = expression.slice(parsed.end)
			if (trailing.trim()) return describeExpressionError("Unexpected token", trailing)
		} catch (error: any) {
			const message = error.message.replace(/\s*\(\d+:\d+\)$/, "")
			return describeExpressionError(message, expression.slice(error.pos ?? 0))
		}
	}
	return null
}

function describeExpressionError(message: string, remaining: string) {
	const token = remaining.trim().split(/\s/)[0]?.slice(0, 20)
	return token ? `${message} near '${token}'` : message
}

function walkAST(node: any, callback: (node: Node) => void) {
	if (!node || typeof node !== "object") return

	callback(node)

	for (const key of Object.keys(node)) {
		const child = node[key]
		if (Array.isArray(child)) {
			for (const item of child) {
				if (item && typeof item === "object" && item.type) {
					walkAST(item, callback)
				}
			}
		} else if (child && typeof child === "object" && child.type) {
			walkAST(child, callback)
		}
	}
}
