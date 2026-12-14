frappe.ui.PrintPages = class PrintPages {
	static find_breaks({ sheet, breaks }) {
		const style = getComputedStyle(sheet);
		const pad_top = parseFloat(style.paddingTop);
		const height = parseFloat(style.minHeight) - pad_top - parseFloat(style.paddingBottom);
		if (!(height > 0)) return null;

		const rect = sheet.getBoundingClientRect();
		const scale = sheet.currentCSSZoom
			? 1 / sheet.currentCSSZoom
			: sheet.offsetHeight / (rect.height || 1);
		const y = (top) => (top - rect.top) * scale - pad_top;
		const atoms = [];
		const add = (r) => r.height > 0.5 && atoms.push([y(r.top), y(r.bottom)]);
		const forced = [];
		const avoid_after = [];

		const range = sheet.ownerDocument.createRange();
		const is_page = (value) => ["page", "always", "left", "right"].includes(value);
		const group = (row, r) => {
			const span = Math.max(1, ...[...row.cells].map((cell) => cell.rowSpan));
			if (span < 2) return r;
			const rows = row.parentElement.rows;
			const last = rows[Math.min(rows.length, row.sectionRowIndex + span) - 1];
			const bottom = last.getBoundingClientRect().bottom;
			return (bottom - r.top) * scale > height
				? r
				: { top: r.top, bottom, height: r.height };
		};
		const visit = (parent) => {
			for (const node of parent.childNodes) {
				if (node.nodeType === Node.TEXT_NODE) {
					if (!node.data.trim()) continue;
					range.selectNodeContents(node);
					[...range.getClientRects()].forEach(add);
					continue;
				}
				if (node.nodeType !== Node.ELEMENT_NODE) continue;
				const el_style = getComputedStyle(node);
				if (el_style.display === "none") continue;
				const r = node.getBoundingClientRect();
				const row = node.matches("tr:not(.print-repeating-frame > * > tr)");
				if (
					row ||
					node.matches("img, svg, canvas, video, iframe, input, textarea, select") ||
					el_style.breakInside.startsWith("avoid")
				) {
					add(row ? group(node, r) : r);
				}
				if (is_page(el_style.breakBefore)) forced.push(y(r.top));
				if (is_page(el_style.breakAfter) || (breaks && node.matches(breaks))) {
					forced.push(y(r.bottom));
				}
				if (el_style.breakAfter.startsWith("avoid")) avoid_after.push(r);
				if (!row || r.height * scale > height) visit(node);
			}
		};
		visit(sheet);
		atoms.sort((a, b) => a[0] - b[0]);
		avoid_after.forEach((r) => {
			const next = atoms.find(([top]) => top >= y(r.bottom) - 0.5);
			if (next) atoms.push([y(r.top), next[1]]);
		});
		forced.sort((a, b) => a - b);

		const frame = sheet.querySelector(":scope > .print-repeating-frame");
		const band = (part) => (part ? part.getBoundingClientRect().height * scale : 0);
		const head = band(frame?.tHead);
		const foot = band(frame?.tFoot);
		const tail = frame?.tFoot || sheet.querySelector(":scope > .print-footer-once");
		const tables = [...sheet.querySelectorAll("table")]
			.filter(
				(table) =>
					table !== frame && table.tHead?.offsetHeight && table.tBodies[0]?.rows[0]
			)
			.map((table) => {
				const r = table.getBoundingClientRect();
				const head = table.tHead.getBoundingClientRect();
				const widths = (part) =>
					[...(part?.rows || [])].map((row) =>
						[...row.cells].map((cell) => cell.getBoundingClientRect().width * scale)
					);
				atoms.push([
					y(head.top),
					y(table.tBodies[0].rows[0].getBoundingClientRect().bottom),
				]);
				return {
					table,
					top: y(head.bottom),
					bottom: y(r.bottom),
					height: head.height * scale,
					foot: band(table.tFoot),
					left: (r.left - rect.left) * scale - parseFloat(style.paddingLeft),
					right: (rect.right - r.right) * scale - parseFloat(style.paddingRight),
					width: r.width * scale,
					cells: { tHead: widths(table.tHead), tFoot: widths(table.tFoot) },
				};
			});
		const total = tail
			? y(tail.getBoundingClientRect().top)
			: Math.max(
					sheet.clientHeight - pad_top - parseFloat(style.paddingBottom),
					...[...sheet.children].map((el) => y(el.getBoundingClientRect().bottom))
			  );

		const fit = (start, limit) => {
			const room = limit - start;
			const moves = (top, bottom) =>
				bottom - top <= room ||
				!atoms.some(([t, b]) => t < top - 0.5 && b >= bottom - 0.5 && b - t > room);
			let end = limit;
			for (let moved = true; moved; ) {
				moved = false;
				for (const [top, bottom] of atoms) {
					if (
						top > start + 1 &&
						top < end - 0.5 &&
						bottom > end + 0.5 &&
						moves(top, bottom)
					) {
						end = top;
						moved = true;
					}
				}
			}
			return end > start + 1 ? end : limit;
		};

		const pages = [];
		let start = 0;
		while (start < total - 1) {
			const repeat = pages.length
				? tables.filter((t) => t.top < start - 0.5 && t.bottom > start + 0.5)
				: [];
			const room =
				height - (pages.length ? head : 0) - repeat.reduce((sum, t) => sum + t.height, 0);
			const fits = total - start <= room - band(tail);
			const open = (at) => tables.filter((t) => t.top < at - 0.5 && t.bottom > at + 0.5);
			const reserve = !frame?.tFoot && !fits && total - start <= room;
			let limit = fits ? total : start + room - (reserve ? band(tail) : foot);
			if (!fits) limit -= Math.max(0, ...open(limit).map((t) => t.foot));
			if (limit <= start + 1) limit = start + height;
			let end =
				forced.find((at) => at > start + 1 && at < Math.min(limit, total - 1)) ??
				(fits ? total : fit(start, limit));
			if (reserve && atoms.some(([top, bottom]) => top < end - 0.5 && bottom > end + 0.5)) {
				end = forced.find((at) => at > start + 1 && at < total - 1) ?? total;
			}
			pages.push({ start, end, repeat, close: open(end).filter((t) => t.foot) });
			if (reserve && end === total) {
				pages.push({ start: total, end: total, repeat: [], close: [] });
				break;
			}
			start = end;
		}
		return {
			pages,
			frame,
			tail,
			y,
			scale,
			width: rect.width * scale,
			height: sheet.clientHeight - pad_top - parseFloat(style.paddingBottom),
		};
	}

	static measure(sheet, { pages, y, scale }) {
		const cuts = pages.slice(1).map((page) => page.start);
		const geometry = new Map();
		const columns = new Map();
		const stacked = new Set();
		const pruned = new Map();
		const spans = new Map();
		const column_widths = (table) => {
			const rows = [...table.rows];
			const span = (row) => [...row.cells].reduce((sum, cell) => sum + cell.colSpan, 0);
			const count = Math.max(0, ...rows.map(span));
			const row = rows.find((r) => r.cells.length === count);
			if (!row) return null;
			const rects = [...row.cells].map((cell) => cell.getBoundingClientRect());
			const table_style = getComputedStyle(table);
			if (table_style.borderCollapse !== "collapse") {
				return rects.map((r) => r.width * scale);
			}
			const edge = table_style.direction === "rtl" ? (r) => -r.right : (r) => r.left;
			const edges = [...rects.map(edge), edge(rects.at(-1)) + rects.at(-1).width];
			return rects.map((r, i) => (edges[i + 1] - edges[i]) * scale);
		};
		const prunable = (el, kids) => {
			if (el.localName === "table") {
				const widths = column_widths(el);
				if (widths) {
					columns.set(el, { widths, width: el.getBoundingClientRect().width * scale });
				}
				return !!widths;
			}
			if (el.matches("thead, tbody, tfoot, tr")) {
				return columns.has(el.closest("table"));
			}
			return (
				[...el.childNodes].every(
					(node) => node.nodeType !== Node.TEXT_NODE || !node.data.trim()
				) &&
				kids.every(([, kid_style]) => {
					const display = kid_style.display;
					return !display.startsWith("inline") && display !== "contents";
				})
			);
		};
		const visit = (el) => {
			const kids = [...el.children]
				.filter((kid) => !kid.matches("script"))
				.map((kid) => [kid, getComputedStyle(kid)]);
			if (!prunable(el, kids)) return;
			pruned.set(
				el,
				kids
					.map(([kid]) => kid)
					.filter((kid) => !(columns.has(el) && kid.matches("colgroup, col")))
			);
			const style = getComputedStyle(el);
			const column = style.display.endsWith("flex")
				? style.flexDirection === "column" && style.flexWrap === "nowrap"
				: ["block", "flow-root"].includes(style.display);
			if (
				el.matches("thead, tbody, tfoot") ||
				(column &&
					kids.every(
						([, kid_style]) =>
							kid_style.float === "none" &&
							!["absolute", "fixed"].includes(kid_style.position) &&
							kid_style.display !== "list-item"
					))
			) {
				stacked.add(el);
			}
			kids.forEach(([kid, kid_style], i) => {
				if (el.matches("thead, tbody, tfoot")) {
					const span = Math.max(1, ...[...kid.cells].map((cell) => cell.rowSpan));
					if (span > 1) spans.set(kid, kids[Math.min(kids.length, i + span) - 1][0]);
				}
				if (kid_style.display === "none") return;
				const r = kid.getBoundingClientRect();
				const g = {
					top: y(r.top),
					bottom: y(r.bottom),
					width: r.width * scale,
					height: r.height * scale,
					margin_top: kid_style.marginTop,
					margin_bottom: kid_style.marginBottom,
				};
				geometry.set(kid, g);
				if (cuts.some((at) => g.top < at - 0.5 && g.bottom > at + 0.5)) visit(kid);
			});
		};
		visit(sheet);
		return { geometry, columns, stacked, pruned, spans };
	}

	static slice(sheet, { geometry, columns, stacked, pruned, spans }, start, end) {
		const doc = sheet.ownerDocument;
		const box = (node) => {
			const g = geometry.get(node);
			const el = node.cloneNode(false);
			Object.assign(el.style, {
				boxSizing: "border-box",
				width: `${g.width}px`,
				height: `${g.height}px`,
				minHeight: "0",
				marginTop: g.margin_top,
				marginBottom: g.margin_bottom,
				flex: "none",
			});
			return el;
		};
		const filler = (parent, run) => {
			const first = geometry.get(run[0]);
			const height = `${geometry.get(run.at(-1)).bottom - first.top}px`;
			let el;
			if (parent.matches("thead, tbody, tfoot")) {
				el = doc.createElement("tr");
				const cell = el.appendChild(doc.createElement("td"));
				cell.colSpan = 1000;
				Object.assign(cell.style, { height, padding: "0", border: "0" });
			} else {
				el = doc.createElement("div");
				Object.assign(el.style, {
					height,
					marginTop: first.margin_top,
					marginBottom: geometry.get(run.at(-1)).margin_bottom,
					flex: "none",
				});
			}
			if (run.length % 2 === 0) {
				const twin = el.cloneNode(false);
				twin.style.display = "none";
				return [el, twin];
			}
			return [el];
		};
		const copy = (el) => {
			const clone = el.cloneNode(false);
			const { widths, width } = columns.get(el) || {};
			if (widths) {
				Object.assign(clone.style, { width: `${width}px`, tableLayout: "fixed" });
				const group = clone.appendChild(doc.createElement("colgroup"));
				widths.forEach((col) => {
					group.appendChild(doc.createElement("col")).style.width = `${col}px`;
				});
			}
			clone.append(...children(el));
			return clone;
		};
		const children = (parent) => {
			const out = [];
			const section = parent.matches("thead, tbody, tfoot");
			const row = parent.localName === "tr";
			let run = [];
			let carry = null;
			const flush = () => {
				if (!run.length) return;
				if (section) out.push(...filler(parent, run));
				else if (!stacked.has(parent) || run.length < 3) out.push(...run.map(box));
				else out.push(box(run[0]), ...filler(parent, run.slice(1, -1)), box(run.at(-1)));
				run = [];
			};
			for (const node of pruned.get(parent)) {
				const g = geometry.get(node);
				const inside = !g || (g.top >= start - 0.5 && g.bottom <= end + 0.5);
				const outside = g && (g.bottom <= start + 0.5 || g.top >= end - 0.5);
				if (section && outside && g.bottom <= start + 0.5) {
					const last = spans.get(node);
					const reach = (el) => geometry.get(el)?.bottom ?? -Infinity;
					if (last && reach(last) > start + 0.5) {
						flush();
						out.push(node.cloneNode(true));
						if (reach(last) > reach(carry)) carry = last;
						continue;
					}
					if (carry) {
						flush();
						out.push(box(node));
						if (node === carry) carry = null;
						continue;
					}
				}
				if (outside && !row) {
					run.push(node);
					continue;
				}
				flush();
				out.push(inside || !pruned.has(node) ? node.cloneNode(true) : copy(node));
			}
			flush();
			return out;
		};
		return pruned.has(sheet)
			? children(sheet)
			: [...sheet.childNodes]
					.filter(
						(node) => !(node.nodeType === Node.ELEMENT_NODE && node.matches("script"))
					)
					.map((node) => node.cloneNode(true));
	}

	static paginate({ sheet, breaks }) {
		const doc = sheet.ownerDocument;
		const style = getComputedStyle(sheet);
		const inline_style = sheet.style.cssText;
		const start_padding = parseFloat(
			style.direction === "rtl" ? style.paddingRight : style.paddingLeft
		);
		const content_width =
			sheet.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
		let shrink =
			sheet.scrollWidth > sheet.clientWidth + 1
				? Math.max(0.5, content_width / (sheet.scrollWidth - start_padding))
				: 1;
		if (shrink < 1) {
			[
				"width",
				"min-width",
				"max-width",
				"min-height",
				"padding-top",
				"padding-right",
				"padding-bottom",
				"padding-left",
			]
				.map((prop) => [prop, style.getPropertyValue(prop)])
				.filter(([, value]) => value.endsWith("px"))
				.forEach(([prop, value]) =>
					sheet.style.setProperty(prop, `${parseFloat(value) / shrink}px`, "important")
				);
			if (shrink > 0.5 && sheet.scrollWidth > sheet.clientWidth + 1) {
				sheet.style.cssText = inline_style;
				shrink = 1;
			}
		}
		const layout = this.find_breaks({ sheet, breaks });
		if (!layout || (layout.pages.length < 2 && shrink === 1)) {
			sheet.style.cssText = inline_style;
			return [];
		}

		const layers = ["::before", "::after"]
			.map((pseudo) => getComputedStyle(sheet, pseudo))
			.filter((layer) => layer.content !== "none" && layer.backgroundImage !== "none");
		const content = [...sheet.childNodes].filter(
			(node) => !(node.nodeType === Node.ELEMENT_NODE && node.matches("script"))
		);
		const measured = this.measure(sheet, layout);
		const band = (part) => {
			const table = layout.frame.cloneNode(false);
			table.append(part.cloneNode(true));
			return table;
		};
		const container = doc.createElement("div");
		container.className = "preview-pages";
		const reset = {
			margin: "0",
			padding: "0",
			border: "0",
			background: "none",
			boxShadow: "none",
			display: "block",
			height: "auto",
			minHeight: "0",
		};
		const table_part = (t, part) => {
			const table = t.table.cloneNode(false);
			const head = table.appendChild(t.table[part].cloneNode(true));
			[...head.rows].forEach((row, r) =>
				[...row.cells].forEach(
					(cell, c) => (cell.style.width = `${t.cells[part][r][c]}px`)
				)
			);
			Object.assign(table.style, {
				width: `${t.width}px`,
				tableLayout: "fixed",
				margin: `0 ${t.right}px 0 ${t.left}px`,
			});
			let node = table;
			for (let el = t.table.parentElement; el && el !== sheet; el = el.parentElement) {
				const parent = el.cloneNode(false);
				Object.assign(parent.style, reset);
				parent.append(node);
				node = parent;
			}
			return node;
		};
		const pages = layout.pages.map(({ start, end, repeat, close }, i) => {
			const page = doc.createElement("div");
			page.className = `${sheet.className} preview-page`;
			Object.assign(page.style, {
				boxSizing: "border-box",
				width: `${layout.width}px`,
				height: style.minHeight,
				minHeight: style.minHeight,
				padding: style.padding,
				background: style.backgroundColor,
				boxShadow: style.boxShadow,
				borderRadius: style.borderRadius,
				overflow: "clip",
				zoom: shrink,
				position: "relative",
				isolation: "isolate",
				contentVisibility: "auto",
				containIntrinsicSize: `${layout.width}px ${style.minHeight}`,
			});
			layers.forEach((layer) => {
				const el = page.appendChild(doc.createElement("div"));
				Object.assign(el.style, {
					position: "absolute",
					inset: "0",
					zIndex: "-1",
					pointerEvents: "none",
					opacity: layer.opacity,
					backgroundImage: layer.backgroundImage,
					backgroundPosition: layer.backgroundPosition,
					backgroundSize: layer.backgroundSize,
					backgroundRepeat: layer.backgroundRepeat,
					backgroundColor: layer.backgroundColor,
				});
			});
			if (i && layout.frame?.tHead) page.append(band(layout.frame.tHead));

			repeat.forEach((t) => page.append(table_part(t, "tHead")));

			const slice = page.appendChild(doc.createElement("div"));
			Object.assign(slice.style, {
				display: "flow-root",
				height: `${end - start}px`,
				overflow: "clip",
			});
			const flow = slice.appendChild(doc.createElement("div"));
			Object.assign(flow.style, {
				display: style.display === "flex" ? "flex" : "flow-root",
				flexDirection: style.flexDirection,
				minHeight: `${layout.height}px`,
				marginTop: `${-start}px`,
			});
			flow.append(...this.slice(sheet, measured, start, end));
			flow.querySelectorAll("script").forEach((el) => el.remove());
			close.forEach((t) => page.append(table_part(t, "tFoot")));

			const foot = layout.frame?.tFoot
				? band(layout.frame.tFoot)
				: i === layout.pages.length - 1 && layout.tail?.cloneNode(true);
			if (foot) {
				const bottom = page.appendChild(doc.createElement("div"));
				Object.assign(bottom.style, {
					position: "absolute",
					right: style.paddingRight,
					bottom: style.paddingBottom,
					left: style.paddingLeft,
				});
				foot.style.margin = "0";
				bottom.append(foot);
			}
			return container.appendChild(page);
		});

		if (sheet === doc.body) {
			content.forEach(
				(node) =>
					node.nodeType === Node.ELEMENT_NODE && node.classList.add("preview-source")
			);
			doc.body.classList.add("preview-paginated");
			doc.body.append(container);
		} else {
			sheet.classList.add("preview-source");
			sheet.after(container);
		}
		doc.head.appendChild(doc.createElement("style")).textContent = `
			@media screen {
				.preview-source { display: none; }
				body.preview-paginated {
					background: none;
					box-shadow: none;
					padding: 0;
					min-height: 0;
				}
				body.preview-paginated::before,
				body.preview-paginated::after { display: none; }
				.preview-pages .preview-page { margin: 0 auto 24px; }
			}
			@media print { .preview-pages { display: none; } }
		`;
		sheet.style.cssText = inline_style;
		return pages;
	}
};
