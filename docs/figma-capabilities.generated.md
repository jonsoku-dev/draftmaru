# Figma Design coverage / Figma Design 지원 범위

Plugin API typings 1.142.0: 168 op, 155 prop, 62 read, 29 not-exposed, 82 excluded, 0 missing.

## Layers and structure / 레이어와 구조

| Operation | What it does | Plugin API |
| --- | --- | --- |
| `create` | Make a layer. Nest layers with "children"; "key" makes a rerun update the same layer instead of adding a copy. | `createRectangle`, `createLine`, `createEllipse`, `createPolygon` and 18 more |
| `set` | Change properties of existing layers. "expect" stops the batch when a value is no longer what you read. | `resize`, `resizeWithoutConstraints`, `resize`, `resizeWithoutConstraints` and 11 more |
| `move` | Reparent or reorder layers with index, before or after. | `appendChild`, `insertChild` |
| `page-move` | Reorder a page with index, before or after. | `insertChild` |
| `clone` | Duplicate a layer. With "key" a rerun updates the copy instead of adding another. | `clone` |
| `delete` | Remove layers. Runs last. | `remove` |
| `group` | Group layers. | `group` |
| `ungroup` | Dissolve a group or frame. | `ungroup` |
| `aspect-lock` | Lock or unlock the aspect ratio at the current size. | `lockAspectRatio`, `unlockAspectRatio` |
| `rescale` | Scale a layer with its text, strokes and effects (the Scale tool). | `rescale` |

Properties: `name`, `visible`, `locked`, `x`, `y`, `width`, `height`, `rotation`, `relativeTransform`, `constraints`, `expanded`, `sectionContentsHidden`.

Only in the Figma editor / Figma 편집기에서만 가능:

- Sticky notes, code layers and specs in a Design file. createSticky works in FigJam only; code layers and specs have no node type.
- Check designs, compare changes, rulers, snapping and nudge settings. Figma panels and preferences, not document content.

## Auto layout and grid / 오토 레이아웃과 그리드

| Operation | What it does | Plugin API |
| --- | --- | --- |
| `reorder-tracks` | Move grid rows or columns. "to" counts in the original order. | `reorderRows`, `reorderColumns` |

Properties: `layoutMode`, `layoutWrap`, `paddingTop`, `paddingRight`, `paddingBottom`, `paddingLeft`, `itemSpacing`, `counterAxisSpacing`, `primaryAxisAlignItems`, `counterAxisAlignItems`, `counterAxisAlignContent`, `itemReverseZIndex`, `strokesIncludedInLayout`, `layoutSizingHorizontal`, `layoutSizingVertical`, `layoutPositioning`, `layoutGrow`, `layoutAlign`, `minWidth`, `maxWidth`, `minHeight`, `maxHeight`, `gridRowCount`, `gridColumnCount`, `gridRowGap`, `gridColumnGap`, `gridRowSizes`, `gridColumnSizes`, `gridAutoTracks`, `gridItemsPositioning`, `gridCell`, `gridRowSpan`, `gridColumnSpan`, `gridChildHorizontalAlign`, `gridChildVerticalAlign`, `layoutGrids`, `gridStyle`, `guides`.

Only in the Figma editor / Figma 편집기에서만 가능:

- Switch the auto layout version. Not in the Plugin API.

## Fill, stroke, effects and shape / 채우기, 선, 효과, 모양

Properties: `fills`, `fillStyle`, `strokes`, `strokeStyle`, `strokeWeight`, `strokeTopWeight`, `strokeRightWeight`, `strokeBottomWeight`, `strokeLeftWeight`, `strokeAlign`, `strokeJoin`, `strokeCap`, `strokeMiterLimit`, `dashPattern`, `complexStrokeProperties`, `variableWidthStrokeProperties`, `effects`, `effectStyle`, `opacity`, `blendMode`, `isMask`, `maskType`, `cornerRadius`, `topLeftRadius`, `topRightRadius`, `bottomLeftRadius`, `bottomRightRadius`, `cornerSmoothing`, `clipsContent`, `backgrounds`, `arcData`, `pointCount`, `innerRadius`, `transform3d`, `transformOrigin`, `scene3d`.

Only in the Figma editor / Figma 편집기에서만 가능:

- File colour profile and eyedropper. documentColorProfile is readonly.
- Make, edit, expand or vectorise images; remove a background. Figma AI only. Bring finished images through "images".

## Typography / 타이포그래피

| Operation | What it does | Plugin API |
| --- | --- | --- |
| `text-range` | Style part of a text layer, by position or by matching text. | `setRange...` |
| `text-edit` | Insert, delete or replace text and keep the styles around it. | `insertCharacters`, `deleteCharacters` |

Properties: `characters`, `fontName`, `fontSize`, `lineHeight`, `letterSpacing`, `textStyle`, `textAlignHorizontal`, `textAlignVertical`, `textAutoResize`, `textTruncation`, `maxLines`, `textCase`, `textDecoration`, `textDecorationStyle`, `textDecorationOffset`, `textDecorationThickness`, `textDecorationColor`, `textDecorationSkipInk`, `textWrapStyle`, `paragraphSpacing`, `paragraphIndent`, `listSpacing`, `hangingPunctuation`, `hangingList`, `leadingTrim`, `hyperlink`, `autoRename`, `textPathStartData`.

Only in the Figma editor / Figma 편집기에서만 가능:

- OpenType feature toggles. openTypeFeatures is readonly in the Plugin API.
- Right-to-left text direction. Not in the Plugin API.
- Font upload. Not in the Plugin API.

## Vector and boolean / 벡터와 불리언

| Operation | What it does | Plugin API |
| --- | --- | --- |
| `boolean` | Combine shapes and keep them editable. | `union`, `subtract`, `intersect`, `exclude` |
| `flatten` | Merge layers into one vector. | `flatten` |
| `outline-stroke` | Make a vector from the stroke. The source stays. | `outlineStroke` |
| `transform-group` | Repeat layers along a line or a circle, live. | `transformGroup` |

Properties: `vectorNetwork`, `vectorPaths`, `handleMirroring`, `booleanOperation`, `transformModifiers`.

Only in the Figma editor / Figma 편집기에서만 가능:

- Shape builder, cut, eraser, lasso, offset path, simplify, custom brushes. No Plugin API member. Compute the geometry and write vectorNetwork.

## Components, variants and slots / 컴포넌트, 베리언트, 슬롯

| Operation | What it does | Plugin API |
| --- | --- | --- |
| `component-from` | Turn a frame into a component in place. With "key", or on a frame made with "key", a rerun keeps the component. | `createComponentFromNode` |
| `variants` | Combine components named "Prop=Value, Prop=Value" into a set, laid out as a grid. "key" makes a rerun update the same set. | `combineAsVariants` |
| `prop-add` | Add a component property and connect it to layers. "ifExists" as in style-create. | `addComponentProperty` |
| `prop-edit` | Rename a component property or change its default. | `editComponentProperty` |
| `prop-delete` | Remove a component property. | `deleteComponentProperty` |
| `instance-props` | Set property and variant values of an instance. | `setProperties` |
| `instance-swap` | Swap the component of an instance and keep its overrides. | `swapComponent`, `mainComponent` |
| `instance-reset` | Reset all overrides of an instance. | `removeOverrides` |
| `instance-detach` | Turn an instance into a frame. | `detachInstance` |
| `slot-create` | Add a slot to a component. "key" makes a rerun update the same slot. | `createSlot` |
| `slot-reset` | Reset a slot to its default content. | `resetSlot` |

Properties: `componentPropertyReferences`, `isExposedInstance`, `scaleFactor`, `description`, `descriptionMarkdown`, `documentationLinks`.

Only in the Figma editor / Figma 편집기에서만 가능:

- Publish, unpublish, enable or update a library; one-step library swap. No Plugin API member. Use the Assets panel.

## Styles / 스타일

| Operation | What it does | Plugin API |
| --- | --- | --- |
| `style-create` | Create a colour, text, effect, grid or animation style. "ifExists": "update" brings a style of the same name and kind to these values, "reuse" keeps it, "error" (default) stops. | `createPaintStyle`, `createTextStyle`, `createEffectStyle`, `createGridStyle` and 1 more |
| `style-set` | Change a style everywhere it is used. | `setBoundVariable` |
| `style-delete` | Delete a style. Runs last. | `remove` |
| `style-move` | Reorder a style or a style folder. "after": null moves it to the top. | `moveLocalPaintStyleAfter`, `moveLocalTextStyleAfter`, `moveLocalEffectStyleAfter`, `moveLocalGridStyleAfter` and 6 more |

## Variables, modes and tokens / 변수, 모드, 토큰

| Operation | What it does | Plugin API |
| --- | --- | --- |
| `collection-create` | Create a collection with its modes. "ifExists": "update" adds missing modes to a collection of that name and never removes one. | `createVariableCollection` |
| `collection-extend` | Extend a collection, for example for a brand. "ifExists" as in collection-create. | `extend`, `extendLibraryCollectionByKeyAsync` |
| `collection-set` | Rename or hide a collection. | `name`, `hiddenFromPublishing` |
| `collection-delete` | Delete a collection with its variables. Runs last. | `remove` |
| `mode-add` | Add a mode. "ifExists": "reuse" accepts one of that name. | `addMode` |
| `mode-rename` | Rename a mode. | `renameMode` |
| `mode-remove` | Remove a mode. Runs last. | `removeMode`, `removeMode` |
| `variable-create` | Create a variable with a value per mode. "*" sets every mode. "ifExists" as in style-create. | `createVariable` |
| `variable-set` | Change values, aliases, scopes, code syntax or the name. | `name`, `description`, `hiddenFromPublishing`, `scopes` and 5 more |
| `variable-delete` | Delete a variable. Runs last. | `remove` |

Properties: `bind`, `modes`.

Only in the Figma editor / Figma 편집기에서만 가능:

- Reorder modes or collections, set the default mode. Not in the Plugin API. Create modes in the order you need.
- Reorder or group variables by hand. Not in the Plugin API. Variables keep creation order; "/" in the name makes groups.

## Prototype / 프로토타입

Properties: `reactions`, `flowStartingPoints`, `overflowDirection`, `numberOfFixedChildren`, `prototypeBackgrounds`.

Only in the Figma editor / Figma 편집기에서만 가능:

- Overlay position, backdrop and close on outside click. Readonly in the Plugin API. A reaction can give a relative "offset".
- Sticky scroll position. No Plugin API member. numberOfFixedChildren fixes layers instead.
- Prototype device, playback and screen-reader mode. No Plugin API member.
- Easing or timing variables on interactions, video autoplay and loop. No Plugin API member.

## Motion / 모션

| Operation | What it does | Plugin API |
| --- | --- | --- |
| `motion-track` | Animate one field with keyframes [[seconds, value, easing]]. | `applyManualKeyframeTrack` |
| `motion-track-remove` | Remove a keyframe track. | `removeManualKeyframeTrack` |
| `motion-apply` | Apply an animation style of the file or of Figma ("look --list animations"). | `applyAnimationStyle` |
| `motion-unapply` | Remove an applied animation style. | `removeAnimationStyle` |
| `motion-duration` | Set the length of a timeline in seconds. | `setTimelineDuration` |
| `motion-entry-add` | Add a Figma animation to a custom animation style. | `addAnimationEntryAsync` |
| `motion-entry-remove` | Remove an animation from a custom animation style. | `removeAnimationEntry` |

Only in the Figma editor / Figma 편집기에서만 가능:

- Loop mode, audio, curved paths, motion origin, Lottie and animated SVG export. No Plugin API member.

## Handoff and file / 전달과 파일

| Operation | What it does | Plugin API |
| --- | --- | --- |
| `annotation-category` | Create an annotation category, or edit one given in "category". | `addAnnotationCategoryAsync`, `setColor`, `setLabel` |
| `annotation-category-delete` | Delete an annotation category. | `remove` |
| `dev-resource-add` | Link a URL to a layer for developers. | `addDevResourceAsync` |
| `dev-resource-edit` | Change a developer link. | `editDevResourceAsync` |
| `dev-resource-delete` | Remove a developer link. | `deleteDevResourceAsync` |
| `data-set` | Store shared data on a layer, a style, a variable or the page. | `setSharedPluginData` |
| `thumbnail` | Set the file thumbnail. null resets it. | `setFileThumbnailNodeAsync` |
| `version-save` | Save a named version of the file. | `saveVersionHistoryAsync` |
| `select` | Select layers for the user and zoom to them. | `selection`, `selectedTextRange`, `scrollAndZoomIntoView` |

Properties: `annotations`, `devStatus`, `exportSettings`.

Only in the Figma editor / Figma 편집기에서만 가능:

- Measurements. Can only be written in Dev Mode; this plugin runs in Design mode.
- Comments. REST API or Figma only; not in the Plugin API.
- Create, review or merge a branch. Not in the Plugin API.
- Share settings and permissions. Not in the Plugin API.
- Restore a version. Not in the Plugin API. version-save makes a restore point.

## Readable in the Plugin API, but not through a command / Plugin API로 읽을 수 있지만 명령이 없는 정보

- `ExportMixin.exportAsync`: a render gives PNG, JPG, SVG or PDF. MP4, GIF and WebM are not offered.
- `PluginAPI.getSelectionColors`: look gives the colours of each layer
- `PluginAPI.getFontFamilyVariationAxes`: the list of fonts names the styles, not the axes of a variable font
- `PluginAPI.getImageByHash`: images are read through a render
- `PluginAPI.getFileThumbnailNode`: the thumbnail can be set, not read
- `PluginAPI.getSlideGrid`, `PluginAPI.getCanvasGrid`: Figma Slides or Buzz only
- `TeamLibraryAPI.getAvailableLibraryVariableCollectionsAsync`, `TeamLibraryAPI.getVariablesInLibraryCollectionAsync`: needs the "teamlibrary" permission in the plugin manifest; a published variable is reached by its "key:"
- `BaseNodeMixin.getRelaunchData`, `PluginDataMixin.getPluginDataKeys`, `PluginDataMixin.getSharedPluginDataKeys`: data of plugins, not design content
- `BaseNodeMixin.getCSSAsync`: look gives the values themselves; Dev Mode shows the CSS
- `BaseNodeMixin.getTopLevelFrame`, `ChildrenMixin.findChildren`, `ChildrenMixin.findChild`, `ChildrenMixin.findAll`, `ChildrenMixin.findOne`, `DocumentNode.findChildren`, `DocumentNode.findChild`, `DocumentNode.findAll`, `DocumentNode.findOne`: the bridge finds layers by id, key and name path
- `PublishableMixin.getPublishStatusAsync`, `Variable.getPublishStatusAsync`, `VariableCollection.getPublishStatusAsync`: no command tells whether an item is published
- `MeasurementsMixin.getMeasurements`, `MeasurementsMixin.getMeasurementsForNode`: Dev Mode only
- `ComponentNode.getInstancesAsync`, `BaseStyleMixin.getStyleConsumersAsync`: no command lists the uses of a component or style
- `Variable.valuesByModeForCollectionAsync`: look gives the values of the modes of its own collection

