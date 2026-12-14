const fs = require("fs");
const zlib = require("zlib");
const { promisify } = require("util");

const brotli = promisify(zlib.brotliCompress);
const COMPRESSIBLE = /\.(js|css)$/;

async function precompress(metafiles) {
	const files = metafiles
		.flatMap((metafile) => Object.keys(metafile.outputs))
		.filter((file) => COMPRESSIBLE.test(file) && !fs.existsSync(`${file}.br`));

	await Promise.all(files.map(write_brotli));
}

async function write_brotli(file) {
	const source = await fs.promises.readFile(file);
	const compressed = await brotli(source, {
		params: {
			[zlib.constants.BROTLI_PARAM_QUALITY]: 10,
			[zlib.constants.BROTLI_PARAM_SIZE_HINT]: source.length,
		},
	});
	const partial = `${file}.br.partial`;
	await fs.promises.writeFile(partial, compressed);
	await fs.promises.rename(partial, `${file}.br`);
}

module.exports = { precompress };
