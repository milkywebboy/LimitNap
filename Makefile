.PHONY: all build demo test smoke preview install

all: build
build:
	bash scripts/build.sh
demo:
	@python3 -I -B scripts/demo.py
test:
	python3 -B -m unittest discover -s tests -v
ifeq ($(shell uname -s),Darwin)
	@mkdir -p .build
	xcrun swiftc -swift-version 5 -target "$$(uname -m)-apple-macos13.0" macos/Model.swift macos/StatusMenu.swift macos/StatusBadge.swift macos/WatchPicker.swift macos/ProviderLogo.swift macos/UpdateCheck.swift tests/UpdateTests.swift tests/PanelTests.swift -o .build/panel-tests
	.build/panel-tests
endif
smoke:
	python3 -B scripts/smoke_codex.py
preview: build
	dist/LimitNap.app/Contents/MacOS/LimitNap --preview docs/menu.png --en
	dist/LimitNap.app/Contents/MacOS/LimitNap --preview docs/menu-ja.png --ja --dark
install: build
	@mkdir -p "$(HOME)/Applications"
	@test ! -e "$(HOME)/Applications/LimitNap.app" || (echo "Quit and move the existing LimitNap.app before reinstalling." && exit 1)
	ditto dist/LimitNap.app "$(HOME)/Applications/LimitNap.app"
	open "$(HOME)/Applications/LimitNap.app" --args --show
