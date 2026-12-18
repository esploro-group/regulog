//! Error types for regulog Core Engine

use thiserror::Error;

/// Main error type for regulog operations
#[derive(Error, Debug)]
pub enum RegulogError {
    #[error("Vector search error: {0}")]
    VectorSearch(#[from] VectorError),

    #[error("SRF format error: {0}")]
    SrfFormat(#[from] SrfError),

    #[error("Rule processing error: {0}")]
    RuleProcessing(#[from] ProcessingError),

    #[error("Compliance engine error: {0}")]
    ComplianceEngine(#[from] ComplianceError),

    #[error("I/O error: {0}")]
    Io(#[from] std::io::Error),

    #[error("Serialization error: {0}")]
    Serialization(#[from] bincode::Error),

    #[error("JSON error: {0}")]
    Json(#[from] serde_json::Error),

    #[error("Invalid configuration: {message}")]
    InvalidConfig { message: String },

    #[error("Resource not found: {resource}")]
    NotFound { resource: String },

    #[error("Performance constraint violated: {constraint}, actual: {actual}")]
    PerformanceViolation { constraint: String, actual: String },
}

/// Vector search specific errors
#[derive(Error, Debug)]
pub enum VectorError {
    #[error("Index not initialized")]
    IndexNotInitialized,

    #[error("Invalid embedding dimension: expected {expected}, got {actual}")]
    InvalidDimension { expected: usize, actual: usize },

    #[error("Search timeout after {timeout_ms}ms")]
    SearchTimeout { timeout_ms: u64 },

    #[error("USearch error: {message}")]
    USearchError { message: String },

    #[error("Memory mapping error: {0}")]
    MemoryMap(#[from] std::io::Error),
}

/// SRF format specific errors
#[derive(Error, Debug)]
pub enum SrfError {
    #[error("Invalid SRF magic number: {magic:?}")]
    InvalidMagic { magic: [u8; 8] },

    #[error("Unsupported SRF version: {version}")]
    UnsupportedVersion { version: u32 },

    #[error("Corrupted SRF file: checksum mismatch")]
    CorruptedFile,

    #[error("Index out of bounds: index {index}, max {max}")]
    IndexOutOfBounds { index: u64, max: u64 },

    #[error("Compression error: {message}")]
    Compression { message: String },

    #[error("Invalid rule data at offset {offset}")]
    InvalidRuleData { offset: u64 },

    #[error("SRF header is {size} bytes, larger than the {max}-byte header slot")]
    HeaderTooLarge { size: usize, max: usize },
}

/// Rule processing specific errors
#[derive(Error, Debug)]
pub enum ProcessingError {
    #[error("PDF processing failed: {message}")]
    PdfProcessing { message: String },

    #[error("Rule extraction failed: {message}")]
    RuleExtraction { message: String },

    #[error("Embedding computation failed: {message}")]
    EmbeddingComputation { message: String },

    #[error("Quality test failed: score {score:.2}, threshold {threshold:.2}")]
    QualityTestFailed { score: f32, threshold: f32 },

    #[error("Processing timeout after {timeout_ms}ms")]
    ProcessingTimeout { timeout_ms: u64 },
}

/// Compliance engine specific errors
#[derive(Error, Debug)]
pub enum ComplianceError {
    #[error("Soufflé execution failed: {message}")]
    SouffleExecution { message: String },

    #[error("Squirrel execution failed: {message}")]
    SquirrelExecution { message: String },

    #[error("Rule compilation failed: {rule_id}")]
    RuleCompilation { rule_id: String },

    #[error("Verification failed: {reason}")]
    VerificationFailed { reason: String },

    #[error("Invalid entity data: {message}")]
    InvalidEntityData { message: String },
}

/// Convenience type alias for regulog Results
pub type Result<T> = std::result::Result<T, RegulogError>;

/// Helper trait for adding context to errors
pub trait ErrorContext<T> {
    fn with_context(self, context: &str) -> Result<T>;
}

impl<T, E> ErrorContext<T> for std::result::Result<T, E>
where
    E: Into<RegulogError>,
{
    fn with_context(self, context: &str) -> Result<T> {
        self.map_err(|e| {
            let base_error = e.into();
            match base_error {
                RegulogError::InvalidConfig { message } => RegulogError::InvalidConfig {
                    message: format!("{}: {}", context, message),
                },
                other => other,
            }
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_error_chain() {
        let io_error = std::io::Error::new(std::io::ErrorKind::NotFound, "file not found");
        let regulog_error: RegulogError = io_error.into();

        match regulog_error {
            RegulogError::Io(_) => (),
            _ => panic!("Expected IO error"),
        }
    }

    #[test]
    fn test_error_context() {
        let result: std::result::Result<(), std::io::Error> =
            Err(std::io::Error::new(std::io::ErrorKind::NotFound, "file not found"));

        let with_context = result.with_context("loading configuration");
        assert!(with_context.is_err());
    }
}