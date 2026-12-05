# Autoload "ThemeManager" - Active theme + color palette
extends Node

signal theme_changed

const THEMES := {
	"albums-jeunesse-2": {
		"label_fr": "Albums illustrés",
		"label_en": "Picture Books",
		"tres": "res://themes/albums-jeunesse-2.tres",
		"background": "res://assets/images/backgrounds/albums-jeunesse-2.png"
	},
	"albums-jeunesse": {
		"label_fr": "Albums jeunesse",
		"label_en": "Children's Books",
		"tres": "res://themes/albums-jeunesse.tres",
		"background": "res://assets/images/backgrounds/albums-jeunesse.png"
	},
	":random": {
		"label_fr": "Aléatoire",
		"label_en": "Random",
		"tres": "",
		"background": ""
	},
	"aventure-imaginaire": {
		"label_fr": "Aventure imaginaire",
		"label_en": "Imaginary Adventure",
		"tres": "res://themes/aventure-imaginaire.tres",
		"background": "res://assets/images/backgrounds/aventure-imaginaire.png"
	},
	"bd": {
		"label_fr": "Bande dessinée",
		"label_en": "Comics",
		"tres": "res://themes/bd.tres",
		"background": "res://assets/images/backgrounds/bd.png"
	},
	"bd-humour-3": {
		"label_fr": "BD déjantée",
		"label_en": "Wacky Comics",
		"tres": "res://themes/bd-humour-3.tres",
		"background": "res://assets/images/backgrounds/bd-humour-3.png"
	},
	"bd-humour-1": {
		"label_fr": "BD rigolote",
		"label_en": "Funny Comics",
		"tres": "res://themes/bd-humour-1.tres",
		"background": "res://assets/images/backgrounds/bd-humour-1.webp"
	},
	"bcd": {
		"label_fr": "Bibliothèque",
		"label_en": "Library",
		"tres": "res://themes/bcd.tres",
		"background": "res://assets/images/backgrounds/bcd.png"
	},
	"bcd2": {
		"label_fr": "Bibliothèque bleue",
		"label_en": "Blue Library",
		"tres": "res://themes/bcd2.tres",
		"background": "res://assets/images/backgrounds/bcd2.png"
	},
	"toys": {
		"label_fr": "Bibliothèque de jouets",
		"label_en": "Toy Library",
		"tres": "res://themes/toys.tres",
		"background": "res://assets/images/backgrounds/toys.webp"
	},
	"brique-3": {
		"label_fr": "Briques arc-en-ciel",
		"label_en": "Rainbow Bricks",
		"tres": "res://themes/brique-3.tres",
		"background": "res://assets/images/backgrounds/brique-3.png"
	},
	"brique-2": {
		"label_fr": "Briques pastel",
		"label_en": "Pastel Bricks",
		"tres": "res://themes/brique-2.tres",
		"background": "res://assets/images/backgrounds/brique-2.png"
	},
	"brique-1": {
		"label_fr": "Briques vives",
		"label_en": "Bright Bricks",
		"tres": "res://themes/brique-1.tres",
		"background": "res://assets/images/backgrounds/brique-1.png"
	},
	"chaton": {
		"label_fr": "Chaton",
		"label_en": "Kitten",
		"tres": "res://themes/chaton.tres",
		"background": "res://assets/images/backgrounds/chaton.png"
	},
	"anatole": {
		"label_fr": "Classe BD",
		"label_en": "Comic Classroom",
		"tres": "res://themes/anatole.tres",
		"background": "res://assets/images/backgrounds/anatole.png"
	},
	"conte": {
		"label_fr": "Conte",
		"label_en": "Fairy Tale",
		"tres": "res://themes/conte.tres",
		"background": "res://assets/images/backgrounds/conte.png"
	},
	"toto": {
		"label_fr": "École des lecteurs",
		"label_en": "Young Readers",
		"tres": "res://themes/toto.tres",
		"background": "res://assets/images/backgrounds/toto.png"
	},
	"forest": {
		"label_fr": "Forêt enchantée",
		"label_en": "Enchanted Forest",
		"tres": "res://themes/forest.tres",
		"background": "res://assets/images/backgrounds/forest.png"
	},
	"gaulois": {
		"label_fr": "Gaulois",
		"label_en": "Gauls",
		"tres": "res://themes/gaulois.tres",
		"background": "res://assets/images/backgrounds/gaulois.png"
	},
	"halloween": {
		"label_fr": "Halloween à la bibliothèque",
		"label_en": "Halloween Library",
		"tres": "res://themes/halloween.tres",
		"background": "res://assets/images/backgrounds/halloween.webp"
	},
	"halloween-2": {
		"label_fr": "Halloween pixel",
		"label_en": "Pixel Halloween",
		"tres": "res://themes/halloween-2.tres",
		"background": "res://assets/images/backgrounds/halloween-2.webp"
	},
	"jouets": {
		"label_fr": "Jouets",
		"label_en": "Toys",
		"tres": "res://themes/jouets.tres",
		"background": "res://assets/images/backgrounds/jouets.png"
	},
	"legende": {
		"label_fr": "Légende",
		"label_en": "Legend",
		"tres": "res://themes/legende.tres",
		"background": "res://assets/images/backgrounds/legende.png"
	},
	"popup": {
		"label_fr": "Livres Pop-Up",
		"label_en": "Pop-Up Books",
		"tres": "res://themes/popup.tres",
		"background": "res://assets/images/backgrounds/popup.webp"
	},
	"mexique": {
		"label_fr": "Mexique",
		"label_en": "Mexico",
		"tres": "res://themes/mexique.tres",
		"background": "res://assets/images/backgrounds/mexique.png"
	},
	"noel-2": {
		"label_fr": "Noël à la bibliothèque",
		"label_en": "Christmas Library",
		"tres": "res://themes/noel-2.tres",
		"background": "res://assets/images/backgrounds/noel-2.webp"
	},
	"noel": {
		"label_fr": "Noël au coin du feu",
		"label_en": "Christmas Reading Nook",
		"tres": "res://themes/noel.tres",
		"background": "res://assets/images/backgrounds/noel.webp"
	},
	"noel-3": {
		"label_fr": "Noël en couleurs",
		"label_en": "Christmas in Color",
		"tres": "res://themes/noel-3.tres",
		"background": "res://assets/images/backgrounds/noel-3.webp"
	},
	"pixel-noel": {
		"label_fr": "Noël Pixel",
		"label_en": "Pixel Christmas",
		"tres": "res://themes/pixel-noel.tres",
		"background": "res://assets/images/backgrounds/pixel-noel.webp"
	},
	"pirate": {
		"label_fr": "Pirate",
		"label_en": "Pirate",
		"tres": "res://themes/pirate.tres",
		"background": "res://assets/images/backgrounds/pirate.png"
	},
	"pirates": {
		"label_fr": "Pirates",
		"label_en": "Pirates",
		"tres": "res://themes/pirates.tres",
		"background": "res://assets/images/backgrounds/pirates.png"
	},
	"pixel": {
		"label_fr": "Pixel",
		"label_en": "Pixel",
		"tres": "res://themes/pixel.tres",
		"background": "res://assets/images/backgrounds/pixel.png"
	},
	"pixel-2": {
		"label_fr": "Pixel Pop",
		"label_en": "Pixel Pop",
		"tres": "res://themes/pixel-2.tres",
		"background": "res://assets/images/backgrounds/pixel-2.png"
	},
	"pixel-printemps": {
		"label_fr": "Pixel Printemps",
		"label_en": "Spring Pixel",
		"tres": "res://themes/pixel-printemps.tres",
		"background": "res://assets/images/backgrounds/pixel-printemps.webp"
	},
	"princesse": {
		"label_fr": "Princesse",
		"label_en": "Princess",
		"tres": "res://themes/princesse.tres",
		"background": "res://assets/images/backgrounds/princesse.png"
	},
	"sorciere": {
		"label_fr": "Sorcière",
		"label_en": "Witch",
		"tres": "res://themes/sorciere.tres",
		"background": "res://assets/images/backgrounds/sorciere.png"
	},
	"sorciere-2": {
		"label_fr": "Sorcière lunaire",
		"label_en": "Moon Witch",
		"tres": "res://themes/sorciere-2.tres",
		"background": "res://assets/images/backgrounds/sorciere-2.png"
	},
}

const DEFAULT_THEME := "forest"

var current_theme_name: String = DEFAULT_THEME
var background_texture: Texture2D = null

# Color palette (fallback placeholders - actual values loaded from theme)
var BG              := Color.WHITE
var BG_GRADIENT_END := Color.WHITE
var BG_WHITE        := Color.WHITE
var BG_BUTTON_HOVER := Color.WHITE
var BG_DARK_OVERLAY := Color.BLACK
var TEXT            := Color.BLACK
var TEXT_LIGHT      := Color.BLACK
var TEXT_GRAY_LIGHT := Color.BLACK
var TEXT_GRAY_MEDIUM:= Color.BLACK
var TEXT_DARK       := Color.BLACK
var PRIMARY         := Color.BLACK
var SECONDARY       := Color.BLACK
var ACCENT          := Color.BLACK
var SUCCESS         := Color.BLACK
var ERROR           := Color.BLACK
var WARNING         := Color.BLACK
var INFO            := Color.BLACK
var AVAILABLE       := Color.BLACK
var ON_LOAN         := Color.BLACK
var RESERVED        := Color.BLACK
var NEUTRAL         := Color.BLACK
var BORDER          := Color.BLACK

func _ready() -> void:
	set_theme(DEFAULT_THEME)

func set_theme(name: String) -> void:
	if name == ":random":
		var real_keys := THEMES.keys().filter(func(k): return k != ":random")
		name = real_keys[randi() % real_keys.size()]
	if not THEMES.has(name):
		push_warning("ThemeManager: unknown theme '%s'; falling back to '%s'" % [name, DEFAULT_THEME])
		name = DEFAULT_THEME
	current_theme_name = name
	var cfg: Dictionary = THEMES[name]
	var t := load(cfg["tres"]) as Theme
	if not t:
		push_error("ThemeManager: failed to load theme: " + cfg["tres"])
		return
	get_tree().root.theme = t
	_load_colors(t)
	background_texture = load(cfg["background"]) as Texture2D
	theme_changed.emit()

func _load_colors(t: Theme) -> void:
	if t.has_color("bg",              "BCD"): BG              = t.get_color("bg",              "BCD")
	if t.has_color("bg_gradient_end", "BCD"): BG_GRADIENT_END = t.get_color("bg_gradient_end", "BCD")
	if t.has_color("bg_white",        "BCD"): BG_WHITE        = t.get_color("bg_white",        "BCD")
	if t.has_color("bg_button_hover", "BCD"): BG_BUTTON_HOVER = t.get_color("bg_button_hover", "BCD")
	if t.has_color("bg_dark_overlay", "BCD"): BG_DARK_OVERLAY = t.get_color("bg_dark_overlay", "BCD")
	if t.has_color("text",            "BCD"): TEXT            = t.get_color("text",            "BCD")
	if t.has_color("text_light",      "BCD"): TEXT_LIGHT      = t.get_color("text_light",      "BCD")
	if t.has_color("text_gray_light", "BCD"): TEXT_GRAY_LIGHT = t.get_color("text_gray_light", "BCD")
	if t.has_color("text_gray_medium","BCD"): TEXT_GRAY_MEDIUM= t.get_color("text_gray_medium","BCD")
	if t.has_color("text_dark",       "BCD"): TEXT_DARK       = t.get_color("text_dark",       "BCD")
	if t.has_color("primary",         "BCD"): PRIMARY         = t.get_color("primary",         "BCD")
	if t.has_color("secondary",       "BCD"): SECONDARY       = t.get_color("secondary",       "BCD")
	if t.has_color("accent",          "BCD"): ACCENT          = t.get_color("accent",          "BCD")
	if t.has_color("success",         "BCD"): SUCCESS         = t.get_color("success",         "BCD")
	if t.has_color("error",           "BCD"): ERROR           = t.get_color("error",           "BCD")
	if t.has_color("warning",         "BCD"): WARNING         = t.get_color("warning",         "BCD")
	if t.has_color("info",            "BCD"): INFO            = t.get_color("info",            "BCD")
	if t.has_color("available",       "BCD"): AVAILABLE       = t.get_color("available",       "BCD")
	if t.has_color("on_loan",         "BCD"): ON_LOAN         = t.get_color("on_loan",         "BCD")
	if t.has_color("reserved",        "BCD"): RESERVED        = t.get_color("reserved",        "BCD")
	if t.has_color("neutral",         "BCD"): NEUTRAL         = t.get_color("neutral",         "BCD")
	if t.has_color("border",          "BCD"): BORDER          = t.get_color("border",          "BCD")

# ============================================================================
# Animation utilities (moved from BCDTheme)
# ============================================================================

static func animate_pop_in(node: Control) -> void:
	node.scale = Vector2(0.5, 0.5)
	node.modulate.a = 0.0
	var tween = node.create_tween()
	tween.set_ease(Tween.EASE_OUT)
	tween.set_trans(Tween.TRANS_BACK)
	tween.parallel().tween_property(node, "scale", Vector2(1.0, 1.0), 0.4)
	tween.parallel().tween_property(node, "modulate:a", 1.0, 0.3)

static func animate_success_flash(node: Control) -> void:
	var original_color := node.modulate
	var manager := _manager_node()
	var success_color: Color = manager.get("SUCCESS") if manager != null else Color("#33CC66")
	var tween := node.create_tween()
	tween.tween_property(node, "modulate", success_color, 0.1)
	tween.tween_property(node, "modulate", original_color, 0.3)

static func animate_error_shake(node: Control) -> void:
	# Controls inside containers cannot safely animate their position: the
	# container recalculates it every frame. Use a small scale pulse instead.
	var original_scale := node.scale
	var manager := _manager_node()
	var error_color: Color = manager.get("ERROR") if manager != null else Color("#F24D66")
	var original_modulate := node.modulate
	var tween := node.create_tween()
	tween.tween_property(node, "scale", original_scale * 1.04, 0.06)
	tween.parallel().tween_property(node, "modulate", error_color, 0.06)
	tween.tween_property(node, "scale", original_scale, 0.12)
	tween.tween_property(node, "modulate", original_modulate, 0.12)

# ============================================================================
# Keyboard navigation focus style helper (matching hover look)
# ============================================================================

static func _manager_node() -> Node:
	var main_loop := Engine.get_main_loop()
	if main_loop is SceneTree:
		return (main_loop as SceneTree).get_root().get_node_or_null("ThemeManager")
	return null


static func apply_focus_style(btn: Button) -> void:
	btn.add_theme_stylebox_override("normal", btn.get_theme_stylebox("hover"))
	var hover_color := btn.get_theme_color("font_hover_color")
	btn.add_theme_color_override("font_color", hover_color)
	btn.add_theme_color_override("font_focus_color", hover_color)

static func remove_focus_style(btn: Button) -> void:
	btn.remove_theme_stylebox_override("normal")
	btn.remove_theme_color_override("font_color")
	btn.remove_theme_color_override("font_focus_color")
