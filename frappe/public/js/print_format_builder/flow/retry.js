const FIRST_WAIT = 500;
const LONGEST_WAIT = 4000;
const REFUSED = [401, 403, 404];

export async function call_until_answered(opts, is_needed = () => true) {
	for (let wait = FIRST_WAIT; is_needed(); wait = Math.min(wait * 2, LONGEST_WAIT)) {
		try {
			return (await frappe.call({ silent: true, ...opts })).message;
		} catch (error) {
			if (REFUSED.includes(error.status)) throw error;
		}
		await frappe.utils.sleep(wait);
	}
}
