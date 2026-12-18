//! Page geometry: PDF points to raster pixels, and the refusals that keep it honest.
//!
//! CaseProof already models a source page as a *rasterised page with a rectangle on
//! it*: `application/litigation/viewer_contract.py` (`RasterOverlay`) carries the
//! raster size, the PDF `crop_box`, the rotation and the `user_unit`, and requires
//! the raster's aspect to match the cropped page. The engine's own PDF coordinate
//! basis is `pdf_points_unrotated_bottom_left`
//! (`packages/evidence_kernel/domain/anchors.py`).
//!
//! This module is the client side of that contract and nothing more: it maps a
//! rectangle given in PDF points to a rectangle of pixels on the page image, or it
//! refuses. It does not rasterise, does not read a PDF, and cannot by itself prove
//! that the image is the authentic page; that is the raster producer's job.
//!
//! Rotation is refused rather than approximated: the mapping below is only
//! implemented for an unrotated page, and a rotated page returns
//! `GeometryError::UnsupportedRotation` until the rotated mapping is written and
//! tested against a real rotated document.

/// PDF points, bottom-left origin, as the engine stores them.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct PointRect {
    pub left: f32,
    pub bottom: f32,
    pub right: f32,
    pub top: f32,
}

impl PointRect {
    /// Build from a source that reports top-left origin coordinates, as `pdftotext -bbox`
    /// does: the y values are flipped against the page height before use.
    pub fn from_top_left(page_height: f32, x_min: f32, y_min: f32, x_max: f32, y_max: f32) -> Self {
        PointRect {
            left: x_min,
            bottom: page_height - y_max,
            right: x_max,
            top: page_height - y_min,
        }
    }
}

/// Pixels on the page image, top-left origin, half-open.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct PixelRect {
    pub x: u32,
    pub y: u32,
    pub width: u32,
    pub height: u32,
}

/// What the page image is and how it relates to the page box.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct PageGeometry {
    pub image_width: u32,
    pub image_height: u32,
    /// `left, bottom, right, top` in PDF points, unrotated.
    pub crop_box: [f32; 4],
    pub rotation: u16,
    pub user_unit: f32,
}

/// Why a mapping was refused.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum GeometryError {
    /// The raster's aspect ratio does not match the cropped page.
    AspectMismatch,
    /// The rectangle is not a rectangle, or is empty.
    InvalidRect,
    /// The rectangle falls outside the page box.
    OutsidePage,
    /// Rotated pages are not mapped yet.
    UnsupportedRotation,
    /// The page image or the page box is unusable.
    InvalidPage,
}

impl GeometryError {
    /// Stable machine code, for tests and for the UI.
    pub fn code(&self) -> &'static str {
        match self {
            GeometryError::AspectMismatch => "aspect_mismatch",
            GeometryError::InvalidRect => "invalid_rect",
            GeometryError::OutsidePage => "outside_page",
            GeometryError::UnsupportedRotation => "unsupported_rotation",
            GeometryError::InvalidPage => "invalid_page",
        }
    }
}

impl PageGeometry {
    /// Same acceptance rule as `RasterOverlay.validate_raster_basis`: positive
    /// dimensions, a page box that is a box, a supported rotation, a positive
    /// `user_unit`, and an aspect ratio that agrees within rounding.
    pub fn validate(&self) -> Result<(), GeometryError> {
        let [left, bottom, right, top] = self.crop_box;
        if self.image_width == 0
            || self.image_height == 0
            || !left.is_finite()
            || !bottom.is_finite()
            || !right.is_finite()
            || !top.is_finite()
            || right <= left
            || top <= bottom
            || !(self.user_unit > 0.0)
            || !self.user_unit.is_finite()
        {
            return Err(GeometryError::InvalidPage);
        }
        if !matches!(self.rotation, 0 | 90 | 180 | 270) {
            return Err(GeometryError::InvalidPage);
        }
        let mut native_width = right - left;
        let mut native_height = top - bottom;
        if matches!(self.rotation, 90 | 270) {
            std::mem::swap(&mut native_width, &mut native_height);
        }
        let raster = self.image_width as f32 / self.image_height as f32;
        let native = native_width / native_height;
        let tolerance = 0.02_f32.max(3.0 / self.image_width.min(self.image_height) as f32);
        if (raster - native).abs() > tolerance {
            return Err(GeometryError::AspectMismatch);
        }
        Ok(())
    }

    /// Points per pixel on each axis.
    pub fn scale(&self) -> (f32, f32) {
        let [left, bottom, right, top] = self.crop_box;
        (
            (right - left) / self.image_width as f32,
            (top - bottom) / self.image_height as f32,
        )
    }

    /// Map a PDF-points rectangle to pixels on the page image.
    pub fn to_pixels(&self, rect: &PointRect) -> Result<PixelRect, GeometryError> {
        self.validate()?;
        if self.rotation != 0 {
            return Err(GeometryError::UnsupportedRotation);
        }
        if !(rect.right > rect.left) || !(rect.top > rect.bottom) {
            return Err(GeometryError::InvalidRect);
        }
        let [left, bottom, right, top] = self.crop_box;
        let epsilon = 0.01_f32;
        if rect.left < left - epsilon
            || rect.right > right + epsilon
            || rect.bottom < bottom - epsilon
            || rect.top > top + epsilon
        {
            return Err(GeometryError::OutsidePage);
        }
        let (scale_x, scale_y) = self.scale();
        // PDF points are bottom-left; the image is top-left, so the top of the
        // rectangle is measured down from the top of the page box.
        let x = (rect.left - left) / scale_x;
        let y = (top - rect.top) / scale_y;
        let width = (rect.right - rect.left) / scale_x;
        let height = (rect.top - rect.bottom) / scale_y;
        let clamp = |value: f32, limit: u32| -> u32 {
            value.round().max(0.0).min(limit as f32) as u32
        };
        Ok(PixelRect {
            x: clamp(x, self.image_width),
            y: clamp(y, self.image_height),
            width: clamp(width, self.image_width),
            height: clamp(height, self.image_height),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Real numbers from a synthetic A4 page: LibreOffice PDF, 96 dpi raster,
    /// `pdftotext -bbox` word boxes. Page box 595.304 x 841.89 pt, image 794 x 1123 px.
    fn a4() -> PageGeometry {
        PageGeometry {
            image_width: 794,
            image_height: 1123,
            crop_box: [0.0, 0.0, 595.304, 841.89],
            rotation: 0,
            user_unit: 1.0,
        }
    }

    #[test]
    fn a_word_box_from_a_top_left_source_lands_on_the_right_pixels() {
        // pdftotext reports "loyer" at xMin 140.8, yMin 112.300764, xMax 170.8, yMax 125.300764.
        let rect = PointRect::from_top_left(841.89, 140.8, 112.300764, 170.8, 125.300764);
        let pixels = a4().to_pixels(&rect).expect("mapped");
        assert_eq!(pixels, PixelRect { x: 188, y: 150, width: 40, height: 17 });
    }

    #[test]
    fn a_wrapped_quote_maps_to_one_box_per_rendered_line() {
        // The synthetic page wraps Article 3's quote over two lines. pdftotext reports
        // line 1 at 122.8..506.8 x 169.1..182.1 pt and line 2 at 56.8..122.8 x 180.4..193.4 pt.
        let geometry = a4();
        let line_1 = PointRect::from_top_left(841.89, 122.8, 169.100764, 506.8, 182.100764);
        let line_2 = PointRect::from_top_left(841.89, 56.8, 180.400764, 122.8, 193.400764);
        assert_eq!(
            geometry.to_pixels(&line_1),
            Ok(PixelRect { x: 164, y: 226, width: 512, height: 17 })
        );
        assert_eq!(
            geometry.to_pixels(&line_2),
            Ok(PixelRect { x: 76, y: 241, width: 88, height: 17 })
        );
    }

    #[test]
    fn flipping_y_twice_returns_the_original_top_left_box() {
        let page_height = 841.89;
        let rect = PointRect::from_top_left(page_height, 140.8, 112.3, 170.8, 125.3);
        let back_top = page_height - rect.top;
        let back_bottom = page_height - rect.bottom;
        assert!((back_top - 112.3).abs() < 1e-3);
        assert!((back_bottom - 125.3).abs() < 1e-3);
    }

    #[test]
    fn a_rectangle_outside_the_page_is_refused() {
        let rect = PointRect { left: 600.0, bottom: 10.0, right: 640.0, top: 20.0 };
        assert_eq!(a4().to_pixels(&rect), Err(GeometryError::OutsidePage));
    }

    #[test]
    fn an_empty_rectangle_is_refused() {
        let rect = PointRect { left: 10.0, bottom: 10.0, right: 10.0, top: 20.0 };
        assert_eq!(a4().to_pixels(&rect), Err(GeometryError::InvalidRect));
    }

    #[test]
    fn a_raster_whose_aspect_does_not_match_the_page_is_refused() {
        let mut geometry = a4();
        geometry.image_width = 900;
        assert_eq!(geometry.validate(), Err(GeometryError::AspectMismatch));
    }

    #[test]
    fn a_rotated_page_is_refused_rather_than_approximated() {
        let mut geometry = a4();
        geometry.rotation = 90;
        geometry.image_width = 1123;
        geometry.image_height = 794;
        assert_eq!(geometry.validate(), Ok(()), "a rotated raster can still be valid");
        let rect = PointRect { left: 10.0, bottom: 10.0, right: 20.0, top: 20.0 };
        assert_eq!(
            geometry.to_pixels(&rect),
            Err(GeometryError::UnsupportedRotation),
            "the rotated mapping is not implemented, so it must not be guessed"
        );
    }

    #[test]
    fn scale_reports_points_per_pixel() {
        let (scale_x, scale_y) = a4().scale();
        assert!((scale_x - 595.304 / 794.0).abs() < 1e-6);
        assert!((scale_y - 841.89 / 1123.0).abs() < 1e-6);
    }
}
