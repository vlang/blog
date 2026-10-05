interface Speaker {
	speak() string
}

struct MapRecord {
	value map[int]int
}

struct InterfaceRecord {
	value Speaker
}

struct OptionRecord {
	value ?u64
}

struct OptionStringRecord {
	value ?string
}

fn main() {
	println('map=${sizeof(MapRecord)}')
	println('interface=${sizeof(InterfaceRecord)}')
	println('option_u64=${sizeof(OptionRecord)}')
	println('option_string=${sizeof(OptionStringRecord)}')
}
