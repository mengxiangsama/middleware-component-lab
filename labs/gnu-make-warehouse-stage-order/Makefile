.PHONY: all
all: stage/strict.csv stage/naive.csv

stage/strict.csv: orders.csv | stage
	cp "$<" "$@"
	printf '%s\n' strict >> recipe.log

stage/naive.csv: orders.csv stage
	cp "$<" "$@"
	printf '%s\n' naive >> recipe.log

stage:
	mkdir -p "$@"
