# Cases handled, and where they are tested

| Situation | What happens | Test |
|---|---|---|
| Different spelling (`Brocoli`, `Papya`) | fuzzy match, auto if ≥ 0.90 | `test_matcher.test_typos` |
| Words in another order (`BANANA raw`) | order-insensitive | `test_word_order_case_and_whitespace` |
| Farmer name shorter than catalogue name (`Raw Banana`) | matches through a name variant | `test_catalogue_name_is_longer_than_farmer_name` |
| Alternative names (`Spinach`, `Lauki`, `पालक`) | synonym table | `test_other_names_for_the_same_thing` |
| Spacing (`Ridgegourd`) | compact-string check | `test_spacing` |
| Plurals (`Drumsticks`, `Mint Leaves`) | folded | `test_plural` |
| One shared word only (`Green Capsicum` vs `Red Capsicum`) | not a match | `test_shared_word_alone_is_not_enough` |
| Generic word that fits several products (`Banana`, `Apple`) | review, candidates listed | `test_generic_word_matching_several_products_goes_to_review` |
| Same product, several pack sizes, farmer line gives no pack | review + suggestion; never guessed (unless configured) | `test_pack_sizes_are_never_guessed_by_default` |
| Farmer Pack Size (0.25 kg) vs catalogue pack (250 gm) | unit-converted; picks the right row | `test_stock_rises_by_count_of_pack...`, `test_pack_size_picks_the_right_sibling` |
| Farmer pack the catalogue does not have (Rose Apple 0.25 kg) | held, lists the packs that exist | `test_pack_that_the_catalogue_does_not_have...` |
| Single-row product but different pack | held, not overwritten | `test_single_row_product_with_a_different_pack...` |
| Size written in the farmer's name | resolves the pack | `test_size_in_the_name_resolves_the_pack` |
| Product not in catalogue | Unmatched sheet, closest rows shown | `test_not_in_catalogue` |
| Blank / junk product name | Unmatched / Skipped, reported | `test_blank_and_junk_names`, `test_row_with_values_but_no_name...` |
| Typo in a ≤3-letter word | review, not guessed | `test_typo_in_a_very_short_word...` |
| Name already resolved by a person | alias memory wins | `test_alias_overrides_fuzzy_logic` |
| Stale alias (product removed) | ignored with a warning | `test_stale_alias_is_ignored_not_fatal` |
| Blank price on farmer line | existing price kept, noted | `test_blank_price_keeps_existing_price` |
| Blank / text / negative delivered | stock untouched, row flagged | `test_blank_delivered...`, `test_text_in_delivered...`, `test_negative_delivery...` |
| Zero or negative price | not applied | `test_zero_or_negative_price_is_not_applied` |
| Sale price above MRP | prices held, stock still applied | `test_sale_price_above_mrp...` |
| `₹45`, `45/-`, `1,500`, `4.5 kg`, `#N/A`, `N/A`, `-` | cleaned or treated as blank | `test_textnorm.ParseNumber` |
| Fractional quantities (1.5 kg) | exact Decimal arithmetic | `test_fractional_delivery` |
| Price with extra decimals | rounded to 2 dp, noted | `test_price_rounded_to_two_decimals` |
| Delivered > ordered | applied, noted | `test_over_delivery_is_noted` |
| Delivered = 0 | prices update, stock does not | `test_zero_delivery_still_updates_prices...` |
| Value already equal to current | not reported as a change | `test_prices_equal_to_current...` |
| Catalogue stock blank | counted as 0 (configurable to hold) | `test_blank_catalogue_stock...` |
| Catalogue stock stored as text | parsed | `test_stock_stored_as_text_is_understood` |
| Stock cell is a formula with no saved result | not overwritten, row held | `test_formula_stock_without_saved_value...` |
| Two farmer lines, same product, different prices | both held | `test_two_lines_same_product_different_prices...` |
| Identical duplicate lines | held (double entry), or summed by config | `test_identical_lines...` |
| Unit mismatch (kg vs Piece, Piece vs Bundle) | warn (default) or hold | `test_family_mismatch...` |
| Count of Pack present / blank / contradicting Delivered ÷ Pack Size | used / derived / stock held, prices still applied | `test_pack_count_is_derived...`, `test_count_that_contradicts...` |
| Stock mode `literal` | pack columns ignored, delivered added as typed | `test_literal_mode_ignores_the_pack_columns` |
| Farmer unit has no pack size and catalogue pack is not 1 unit | delivered added as-is, noted | `test_pack_mismatch_is_noted_in_literal_mode` |
| Weight line for a Piece row (Papaya) | applied with a note, or held by config | `test_weight_line_for_a_piece_row...` |
| Name shares only a leftover word with another product (Mint Leaves vs 'Oregano Leaves', Beetroot vs a beetroot drink) | unmatched | `test_not_even_offered_for_review` |
| Alternate name inside a longer name (`Butter Fruit`, `Pulav Leaf`) | still matches | `test_a_genuine_alternate_name_inside...` |
| Count of Pack is a formula with no saved result | derived from Delivered ÷ Pack Size | `test_cli.RealFileShape` |
| Repeated item code in catalogue | those rows addressed by Excel row; warned | `test_repeated_item_code_does_not_break_the_run` |
| Blank formatted rows at the bottom of the catalogue | ignored | `test_blank_formatted_rows_at_the_bottom_are_ignored` |
| Units `Punnet`, `ltr`, `250gm` | understood / flagged, not fatal | `test_unknown_units_such_as_punnet...` |
| Catalogue row in category 'Not Used' | updated with a note | note in `engine._resolve_target` |
| Formatting or column-width change nobody asked for | detected, output deleted | `test_verifier_catches_a_formatting_change...`, `test_verifier_catches_a_changed_column_width` |
| Category differs between files | noted, not blocking | `test_category_disagreement...` |
| Header not on row 1, different header words, any column order | detected | `test_title_rows_above_header...`, `test_columns_in_any_order` |
| Misspelled header | fuzzy header match | `test_misspelled_header_is_tolerated` |
| No price columns in farmer file | stock-only run, warning | `test_missing_price_columns_means_stock_only` |
| CSV farmer file, `;` delimiter, cp1252 | read | `test_csv_farmer_with_semicolons_and_cp1252` |
| Farmer workbook with several sheets / a cover sheet | all usable sheets read, others skipped | `test_multiple_farmer_sheets_are_all_read` |
| Empty rows in farmer file | ignored | `test_blank_lines_in_farmer_file_are_ignored` |
| Ids like `0x4r`, `MTIyMw==` | stay text, never reformatted | `test_text_ids_survive` |
| Formatting, widths, number formats, other sheets, freeze panes, filters | preserved | `test_formatting_other_sheets...` |
| Any unintended cell change | detected, output deleted | `test_verifier_catches_collateral_damage` |
| Input file overwritten | refused; always a new timestamped file | `test_input_file_is_never_modified` |
| Same delivery applied twice | refused (exit 3), `--force` to override | `test_double_apply_is_blocked_then_forceable` |
| Two runs in the same second | unique run ids, no overwritten output | covered by the above |
| Corrupt ledger | warned, run continues | `test_corrupt_ledger_does_not_stop_the_run` |
| Missing / corrupt / `.xls` files, missing required column, header-only file, bad config | clear message, exit 1, no output | `test_cli.FailureModes` |
| Dry run | report only, ledger untouched | `test_dry_run_writes_report_only` |
| Human decision fed back | remembered, next run clean | `test_human_decision_is_remembered` |
| Excel float quirk (`22001.0` typed as key) | normalised | same test |
| LLM invents a key / returns junk / is down | discarded, run continues | `test_llm_and_fuzz.LLMSuggestions` |
| LLM prompt contents | names, units, packs only | `test_prompt_contains_no_prices_or_stock` |
| Random garbage input | never crashes; invariants hold | `test_random_garbage_never_raises` |
