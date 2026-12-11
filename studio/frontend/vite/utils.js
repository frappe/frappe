import path from "path"
import fs from "fs"

export function getCommonSiteConfig() {
	const sitesPath = getSitesPath()
	const configPath = sitesPath && path.join(sitesPath, "common_site_config.json")
	return configPath && fs.existsSync(configPath) ? JSON.parse(fs.readFileSync(configPath, "utf8")) : null
}

export function getSiteNames() {
	const sitesPath = getSitesPath()
	if (!sitesPath) return []
	return fs.readdirSync(sitesPath).filter((name) => fs.existsSync(path.join(sitesPath, name, "site_config.json")))
}

function getSitesPath() {
	let currentDir = path.resolve(".")
	while (currentDir !== "/") {
		if (fs.existsSync(path.join(currentDir, "sites")) && fs.existsSync(path.join(currentDir, "apps"))) {
			return path.join(currentDir, "sites")
		}
		currentDir = path.resolve(currentDir, "..")
	}
	return null
}

export function getViteDevServerPort() {
	const commonSiteConfig = getCommonSiteConfig()
	const webserverPort = Number(process.env.FRAPPE_WEB_SERVER_PORT || commonSiteConfig?.webserver_port || 8000)
	return 8080 + (webserverPort - 8000)
}
