struct OptionRecord {
	value ?u64
}

fn main() {
	count := 5_000_000
	mut entries := []OptionRecord{len: count}
	for i in 0 .. count {
		entries[i] = OptionRecord{ value: u64(i) }
	}
	mut sum := u64(0)
	for entry in entries {
		sum += entry.value or { u64(0) }
	}
	assert sum == u64(count) * u64(count - 1) / 2
	println('records=${entries.len} record_bytes=${sizeof(OptionRecord)} sum=${sum}')
}
