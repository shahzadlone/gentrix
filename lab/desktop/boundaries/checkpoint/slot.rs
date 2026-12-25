// Inserted into the pinned Atlas implementation in scratch. The two matrix
// panes have a known maximum geometry and a stable ID, unlike glyphs.
    pub(crate) fn stream(&mut self, pane: usize, image: crate::glyphs::Image) -> Rect {
        assert!(image.width <= 688 && image.height == 448);
        assert_eq!(image.data.len(), image.width as usize * 448 * 4);
        let reserved = match self.streams[pane] {
            Some(rect) => rect,
            None => {
                let rect = self.packer.pack(688, 448, false).expect("no streaming slot");
                self.streams[pane] = Some(rect);
                self.area_used += (rect.width + Self::RECT_PADDING) * (rect.height + Self::RECT_PADDING);
                eprintln!("RESERVE {pane} {} {}", rect.x, rect.y);
                rect
            }
        };
        let rect = Rect { width: image.width as i32, ..reserved };
        self.new_data.push(ImageData { rect, data: image.data });
        rect
    }
