//! regulog Rule Format (SRF) - Binary format for fast rule loading

use crate::errors::{Result, SrfError};
use crate::vector_engine::RuleMetadata;
use bincode;
use lz4_flex::{compress_prepend_size, decompress_size_prepended};
use memmap2::{Mmap, MmapOptions};
use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::fs::File;
use std::io::{BufWriter, Seek, SeekFrom, Write};
use std::path::Path;
use tracing::{debug, info, warn};
use usearch::{Index, IndexOptions, MetricKind, ScalarKind};

/// SRF file magic number
const SRF_MAGIC: &[u8; 8] = b"RGLOG01\0";
/// Current SRF version.
///
/// Version 2 moved rule data from byte 64 to byte [`SRF_HEADER_SIZE`]. Version 1
/// writers put an 88-byte header into a 64-byte slot, overwriting the start of
/// the first rule, so version 1 files are rejected rather than misread.
const SRF_VERSION: u32 = 2;

/// Size in bytes of the fixed header slot at the start of every SRF file.
///
/// The bincode-encoded [`SRFHeader`] is written at offset 0 and zero-padded to
/// this size; rule data starts right after it. The slot leaves room for the
/// header to grow without moving the data again.
pub const SRF_HEADER_SIZE: usize = 128;

/// SRF file header, stored zero-padded in the first [`SRF_HEADER_SIZE`] bytes.
/// Enhanced for multi-document support.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SRFHeader {
    pub magic: [u8; 8],
    pub version: u32,
    pub rule_count: u64,
    pub source_document_count: u32,        // NEW: Number of source documents
    pub document_index_offset: u64,        // NEW: Offset to document index
    pub rule_provenance_offset: u64,       // NEW: Offset to rule-document mapping
    pub conflict_resolution_offset: u64,   // NEW: Offset to conflict resolution data
    pub index_offset: u64,
    pub vector_offset: u64,
    pub metadata_offset: u64,
    pub checksum: u64,
    pub reserved: [u8; 8],                 // Reduced from 16 to accommodate new fields
}

impl SRFHeader {
    pub fn new(rule_count: u64, index_offset: u64, vector_offset: u64, metadata_offset: u64) -> Self {
        Self {
            magic: *SRF_MAGIC,
            version: SRF_VERSION,
            rule_count,
            source_document_count: 0,
            document_index_offset: 0,
            rule_provenance_offset: 0,
            conflict_resolution_offset: 0,
            index_offset,
            vector_offset,
            metadata_offset,
            checksum: 0, // Will be calculated later
            reserved: [0; 8],
        }
    }

    #[allow(clippy::too_many_arguments)]
    pub fn new_multi_document(
        rule_count: u64,
        source_document_count: u32,
        document_index_offset: u64,
        rule_provenance_offset: u64,
        conflict_resolution_offset: u64,
        index_offset: u64,
        vector_offset: u64,
        metadata_offset: u64,
    ) -> Self {
        Self {
            magic: *SRF_MAGIC,
            version: SRF_VERSION,
            rule_count,
            source_document_count,
            document_index_offset,
            rule_provenance_offset,
            conflict_resolution_offset,
            index_offset,
            vector_offset,
            metadata_offset,
            checksum: 0, // Will be calculated later
            reserved: [0; 8],
        }
    }

    pub fn validate(&self) -> Result<()> {
        if self.magic != *SRF_MAGIC {
            return Err(SrfError::InvalidMagic { magic: self.magic }.into());
        }

        if self.version != SRF_VERSION {
            return Err(SrfError::UnsupportedVersion {
                version: self.version,
            }
            .into());
        }

        Ok(())
    }
}

/// Index entry for fast rule lookup
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SRFRuleIndexEntry {
    pub rule_id_hash: u64,
    pub rule_offset: u64,
    pub rule_size: u32,
    pub rule_type: u8,
    pub domain: u8,
    pub reserved: u16,
}

/// Exemplar cluster for principle-based regulation assessment
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ExemplarCluster {
    pub cluster_id: String,
    pub name: String,
    pub positive_exemplars: Vec<String>,
    pub negative_exemplars: Vec<String>,
    pub weight: f32,
}

/// Complete compiled rule with all components
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SRFCompiledRule {
    pub rule_id: String,
    pub rule_text: String,
    pub datalog_code: String,
    pub squirrel_code: String,
    pub entities: Vec<String>,
    pub relationships: Vec<String>, // Simplified for now
    pub thresholds: Vec<String>,    // Simplified for now
    pub cross_references: Vec<String>,
    pub embedding: Vec<f32>,
    pub metadata: RuleMetadata,
    pub exemplar_clusters: Vec<ExemplarCluster>, // NEW: only used when rule_type == "principle"
    pub confidence_threshold: f32,               // NEW: mirrored from metadata for fast access
}

/// High-performance SRF writer
pub struct SRFWriter {
    writer: BufWriter<File>,
    current_offset: u64,
    rule_index: Vec<SRFRuleIndexEntry>,
}

impl SRFWriter {
    pub fn new<P: AsRef<Path>>(file_path: P) -> Result<Self> {
        let file = File::create(file_path)?;
        let writer = BufWriter::new(file);

        Ok(SRFWriter {
            writer,
            current_offset: SRF_HEADER_SIZE as u64, // Start after header
            rule_index: Vec::new(),
        })
    }

    pub fn write_compiled_rules(&mut self, rules: &[SRFCompiledRule]) -> Result<()> {
        self.write_compiled_rules_with_sources(rules, &[], &HashMap::new())
    }

    pub fn write_compiled_rules_with_sources(
        &mut self,
        rules: &[SRFCompiledRule],
        source_documents: &[crate::multi_document::SourceDocument],
        rule_provenance: &HashMap<String, crate::multi_document::RuleProvenance>,
    ) -> Result<()> {
        info!("Writing {} compiled rules to SRF format with {} source documents",
              rules.len(), source_documents.len());

        // Reserve space for header
        self.writer.seek(SeekFrom::Start(SRF_HEADER_SIZE as u64))?;

        // Collect embeddings and write rule data
        let mut all_embeddings = Vec::new();

        for (i, rule) in rules.iter().enumerate() {
            let rule_offset = self.current_offset;

            // Serialize rule data
            let rule_data = bincode::serialize(rule)?;

            // Write rule size and data
            self.writer.write_all(&(rule_data.len() as u32).to_le_bytes())?;
            self.writer.write_all(&rule_data)?;

            // Collect embedding
            all_embeddings.extend_from_slice(&rule.embedding);

            // Create index entry
            self.rule_index.push(SRFRuleIndexEntry {
                rule_id_hash: self.hash_rule_id(&rule.rule_id),
                rule_offset,
                rule_size: rule_data.len() as u32,
                rule_type: self.encode_rule_type(&rule.metadata.rule_type),
                domain: self.encode_domain(&rule.metadata.domain),
                reserved: 0,
            });

            self.current_offset += 4 + rule_data.len() as u64;

            if (i + 1) % 1000 == 0 {
                debug!("Processed {} rules", i + 1);
            }
        }

        // Write vector section
        let vector_offset = self.current_offset;
        self.write_vector_section(&all_embeddings, rules[0].embedding.len())?;

        // Write metadata section (compressed)
        let metadata_offset = self.current_offset;
        self.write_metadata_section(rules)?;

        // Write multi-document sections if available
        let (document_index_offset, rule_provenance_offset, conflict_resolution_offset) =
            if !source_documents.is_empty() {
                let doc_offset = self.current_offset;
                self.write_document_index(source_documents)?;

                let prov_offset = self.current_offset;
                self.write_rule_provenance(rule_provenance)?;

                let conflict_offset = self.current_offset;
                self.write_conflict_resolutions(rule_provenance)?;

                (doc_offset, prov_offset, conflict_offset)
            } else {
                (0, 0, 0)
            };

        // Write rule index
        let index_offset = self.current_offset;
        self.write_rule_index()?;

        // Write header
        if !source_documents.is_empty() {
            self.write_multi_document_header(
                rules.len() as u64,
                source_documents.len() as u32,
                document_index_offset,
                rule_provenance_offset,
                conflict_resolution_offset,
                index_offset,
                vector_offset,
                metadata_offset,
            )?;
        } else {
            self.write_header(rules.len() as u64, index_offset, vector_offset, metadata_offset)?;
        }

        info!("SRF file written successfully: {} rules, {} bytes",
              rules.len(), self.current_offset);

        Ok(())
    }

    fn write_vector_section(&mut self, embeddings: &[f32], dimension: usize) -> Result<()> {
        debug!("Writing vector section: {} embeddings, dimension {}",
               embeddings.len() / dimension, dimension);

        // Write embedding dimension
        self.writer.write_all(&(dimension as u32).to_le_bytes())?;
        self.current_offset += 4;

        // Write embeddings as binary data
        for &value in embeddings {
            self.writer.write_all(&value.to_le_bytes())?;
        }
        self.current_offset += embeddings.len() as u64 * 4;

        // Create and write USearch index
        self.write_usearch_index(embeddings, dimension)?;

        Ok(())
    }

    fn write_usearch_index(&mut self, embeddings: &[f32], dimension: usize) -> Result<()> {
        // Create USearch index
        let options = IndexOptions {
            dimensions: dimension,
            metric: MetricKind::Cos,
            quantization: ScalarKind::F32,
            connectivity: 16,
            expansion_add: 128,
            expansion_search: 64,
            multi: false,
        };

        let index = Index::new(&options)
            .map_err(|e| SrfError::Compression {
                message: format!("Failed to create USearch index: {}", e),
            })?;

        // Add vectors to index
        let num_vectors = embeddings.len() / dimension;
        index.reserve(num_vectors)
            .map_err(|e| SrfError::Compression {
                message: format!("Failed to reserve index capacity: {}", e),
            })?;
        for i in 0..num_vectors {
            let vector = &embeddings[i * dimension..(i + 1) * dimension];
            index.add(i as u64, vector)
                .map_err(|e| SrfError::Compression {
                    message: format!("Failed to add vector to index: {}", e),
                })?;
        }

        // TODO: Implement proper USearch index serialization
        // For now, just write a placeholder
        warn!("USearch index serialization not yet implemented - writing placeholder");

        let placeholder_data = b"USEARCH_PLACEHOLDER";

        // Write index size and data
        self.writer.write_all(&(placeholder_data.len() as u64).to_le_bytes())?;
        self.writer.write_all(placeholder_data)?;

        self.current_offset += 8 + placeholder_data.len() as u64;

        debug!("USearch index placeholder written: {} bytes", placeholder_data.len());

        Ok(())
    }

    fn write_metadata_section(&mut self, rules: &[SRFCompiledRule]) -> Result<()> {
        debug!("Writing metadata section for {} rules", rules.len());

        for rule in rules {
            let metadata_json = serde_json::to_string(&rule.metadata)?;
            let compressed = compress_prepend_size(metadata_json.as_bytes());

            self.writer.write_all(&compressed)?;
            self.current_offset += compressed.len() as u64;
        }

        Ok(())
    }

    fn write_rule_index(&mut self) -> Result<()> {
        debug!("Writing rule index: {} entries", self.rule_index.len());

        let index_data = bincode::serialize(&self.rule_index)?;
        self.writer.write_all(&index_data)?;
        self.current_offset += index_data.len() as u64;

        Ok(())
    }

    fn write_document_index(&mut self, source_documents: &[crate::multi_document::SourceDocument]) -> Result<()> {
        debug!("Writing document index: {} documents", source_documents.len());

        let doc_data = bincode::serialize(source_documents)?;
        let compressed = compress_prepend_size(&doc_data);

        self.writer.write_all(&compressed)?;
        self.current_offset += compressed.len() as u64;

        Ok(())
    }

    fn write_rule_provenance(&mut self, rule_provenance: &HashMap<String, crate::multi_document::RuleProvenance>) -> Result<()> {
        debug!("Writing rule provenance: {} entries", rule_provenance.len());

        let prov_data = bincode::serialize(rule_provenance)?;
        let compressed = compress_prepend_size(&prov_data);

        self.writer.write_all(&compressed)?;
        self.current_offset += compressed.len() as u64;

        Ok(())
    }

    fn write_conflict_resolutions(&mut self, rule_provenance: &HashMap<String, crate::multi_document::RuleProvenance>) -> Result<()> {
        debug!("Writing conflict resolutions");

        // Collect all conflict resolutions from rule provenance
        let mut all_conflicts = Vec::new();
        for provenance in rule_provenance.values() {
            all_conflicts.extend(provenance.conflict_resolutions.clone());
        }

        let conflict_data = bincode::serialize(&all_conflicts)?;
        let compressed = compress_prepend_size(&conflict_data);

        self.writer.write_all(&compressed)?;
        self.current_offset += compressed.len() as u64;

        Ok(())
    }

    fn write_header(&mut self, rule_count: u64, index_offset: u64, vector_offset: u64, metadata_offset: u64) -> Result<()> {
        let _checksum = self.calculate_checksum()?;

        let header = SRFHeader::new(rule_count, index_offset, vector_offset, metadata_offset);
        self.write_header_slot(&header)?;

        debug!("Header written: {} rules", rule_count);

        Ok(())
    }

    #[allow(clippy::too_many_arguments)]
    fn write_multi_document_header(
        &mut self,
        rule_count: u64,
        source_document_count: u32,
        document_index_offset: u64,
        rule_provenance_offset: u64,
        conflict_resolution_offset: u64,
        index_offset: u64,
        vector_offset: u64,
        metadata_offset: u64,
    ) -> Result<()> {
        let _checksum = self.calculate_checksum()?;

        let header = SRFHeader::new_multi_document(
            rule_count,
            source_document_count,
            document_index_offset,
            rule_provenance_offset,
            conflict_resolution_offset,
            index_offset,
            vector_offset,
            metadata_offset,
        );

        self.write_header_slot(&header)?;

        debug!("Multi-document header written: {} rules, {} documents", rule_count, source_document_count);

        Ok(())
    }

    /// Write `header` at offset 0, zero-padded to [`SRF_HEADER_SIZE`] bytes.
    ///
    /// Fails instead of writing if the encoded header does not fit the slot,
    /// since it would otherwise overwrite the start of the rule data.
    fn write_header_slot(&mut self, header: &SRFHeader) -> Result<()> {
        let mut header_data = bincode::serialize(header)?;
        if header_data.len() > SRF_HEADER_SIZE {
            return Err(SrfError::HeaderTooLarge {
                size: header_data.len(),
                max: SRF_HEADER_SIZE,
            }
            .into());
        }
        header_data.resize(SRF_HEADER_SIZE, 0);

        self.writer.seek(SeekFrom::Start(0))?;
        self.writer.write_all(&header_data)?;
        self.writer.flush()?;

        Ok(())
    }

    fn hash_rule_id(&self, rule_id: &str) -> u64 {
        use std::collections::hash_map::DefaultHasher;
        use std::hash::{Hash, Hasher};

        let mut hasher = DefaultHasher::new();
        rule_id.hash(&mut hasher);
        hasher.finish()
    }

    fn encode_rule_type(&self, rule_type: &str) -> u8 {
        match rule_type {
            "obligation" => 1,
            "prohibition" => 2,
            "permission" => 3,
            "definition" => 4,
            "conditional" => 5,
            "threshold" => 6,
            "procedural" => 7,
            "reporting" => 8,
            "principle" => 9,
            _ => 0, // Unknown
        }
    }

    fn encode_domain(&self, domain: &str) -> u8 {
        match domain {
            "financial_services" => 1,
            "data_privacy" => 2,
            "ai_governance" => 3,
            "healthcare" => 4,
            "environmental" => 5,
            _ => 0, // Unknown
        }
    }

    fn calculate_checksum(&self) -> Result<u64> {
        // Simplified checksum - in production would use proper hash
        Ok(self.current_offset)
    }
}

/// High-performance SRF reader with memory mapping
pub struct SRFReader {
    _file: File,
    mmap: Mmap,
    header: SRFHeader,
    rule_index: Vec<SRFRuleIndexEntry>,
    vector_engine: Option<crate::vector_engine::RegulogVectorEngine>,
    source_documents: Option<Vec<crate::multi_document::SourceDocument>>,
    rule_provenance: Option<HashMap<String, crate::multi_document::RuleProvenance>>,
}

impl SRFReader {
    pub fn new<P: AsRef<Path>>(file_path: P) -> Result<Self> {
        let file = File::open(&file_path)?;
        let mmap = unsafe { MmapOptions::new().map(&file)? };

        // Read and validate header
        let header = Self::read_header(&mmap)?;
        header.validate()?;

        // Read rule index
        let rule_index = Self::read_rule_index(&mmap, &header)?;

        // Read multi-document data if available
        let (source_documents, rule_provenance) = if header.source_document_count > 0 {
            let docs = Self::read_source_documents(&mmap, &header)?;
            let prov = Self::read_rule_provenance(&mmap, &header)?;
            (Some(docs), Some(prov))
        } else {
            (None, None)
        };

        info!("Opened SRF file: {} rules, {} source documents",
              header.rule_count, header.source_document_count);

        Ok(SRFReader {
            _file: file,
            mmap,
            header,
            rule_index,
            vector_engine: None,
            source_documents,
            rule_provenance,
        })
    }

    fn read_header(mmap: &[u8]) -> Result<SRFHeader> {
        if mmap.len() < SRF_HEADER_SIZE {
            return Err(SrfError::CorruptedFile.into());
        }

        // Decode only from the fixed slot, so a header can never be read out of
        // the rule data that follows it.
        let header: SRFHeader = bincode::deserialize(&mmap[..SRF_HEADER_SIZE])?;

        Ok(header)
    }

    fn read_rule_index(mmap: &Mmap, header: &SRFHeader) -> Result<Vec<SRFRuleIndexEntry>> {
        let index_start = header.index_offset as usize;
        if index_start >= mmap.len() {
            return Err(SrfError::IndexOutOfBounds {
                index: header.index_offset,
                max: mmap.len() as u64,
            }.into());
        }

        let index_data = &mmap[index_start..];
        let rule_index: Vec<SRFRuleIndexEntry> = bincode::deserialize(index_data)?;

        Ok(rule_index)
    }

    fn read_source_documents(mmap: &Mmap, header: &SRFHeader) -> Result<Vec<crate::multi_document::SourceDocument>> {
        if header.document_index_offset == 0 {
            return Ok(Vec::new());
        }

        // The document index is followed directly by the rule provenance section.
        let compressed_data = Self::section(
            mmap,
            header.document_index_offset,
            header.rule_provenance_offset,
        )?;
        let decompressed = decompress_size_prepended(compressed_data)
            .map_err(|e| SrfError::Compression {
                message: format!("Failed to decompress source documents: {}", e),
            })?;

        let source_documents: Vec<crate::multi_document::SourceDocument> =
            bincode::deserialize(&decompressed)?;

        Ok(source_documents)
    }

    fn read_rule_provenance(mmap: &Mmap, header: &SRFHeader) -> Result<HashMap<String, crate::multi_document::RuleProvenance>> {
        if header.rule_provenance_offset == 0 {
            return Ok(HashMap::new());
        }

        // Rule provenance is followed directly by the conflict resolution section.
        let compressed_data = Self::section(
            mmap,
            header.rule_provenance_offset,
            header.conflict_resolution_offset,
        )?;
        let decompressed = decompress_size_prepended(compressed_data)
            .map_err(|e| SrfError::Compression {
                message: format!("Failed to decompress rule provenance: {}", e),
            })?;

        let rule_provenance: HashMap<String, crate::multi_document::RuleProvenance> =
            bincode::deserialize(&decompressed)?;

        Ok(rule_provenance)
    }

    /// Bytes of the section `[start, end)`. lz4 sections must be sliced to their
    /// exact length, because the decompressor rejects trailing bytes.
    fn section(mmap: &[u8], start: u64, end: u64) -> Result<&[u8]> {
        if start > end || end > mmap.len() as u64 {
            return Err(SrfError::IndexOutOfBounds {
                index: end.max(start),
                max: mmap.len() as u64,
            }
            .into());
        }
        Ok(&mmap[start as usize..end as usize])
    }

    /// Load vector engine for fast similarity search
    pub fn load_vector_engine(&mut self) -> Result<()> {
        let load_start = std::time::Instant::now();

        // Read vector section
        let vector_start = self.header.vector_offset as usize;
        if vector_start + 4 > self.mmap.len() {
            return Err(SrfError::IndexOutOfBounds {
                index: self.header.vector_offset,
                max: self.mmap.len() as u64,
            }.into());
        }

        // Read embedding dimension
        let dim_bytes = &self.mmap[vector_start..vector_start + 4];
        let dimension = u32::from_le_bytes([dim_bytes[0], dim_bytes[1], dim_bytes[2], dim_bytes[3]]) as usize;

        // Read USearch index
        let embeddings_size = self.header.rule_count as usize * dimension * 4;
        let index_size_start = vector_start + 4 + embeddings_size;

        if index_size_start + 8 > self.mmap.len() {
            return Err(SrfError::CorruptedFile.into());
        }

        let index_size_bytes = &self.mmap[index_size_start..index_size_start + 8];
        let index_size = u64::from_le_bytes([
            index_size_bytes[0], index_size_bytes[1], index_size_bytes[2], index_size_bytes[3],
            index_size_bytes[4], index_size_bytes[5], index_size_bytes[6], index_size_bytes[7],
        ]) as usize;

        let index_data_start = index_size_start + 8;
        if index_data_start + index_size > self.mmap.len() {
            return Err(SrfError::CorruptedFile.into());
        }

        let _index_buffer = &self.mmap[index_data_start..index_data_start + index_size];

        // Create vector engine and load index
        let config = crate::vector_engine::VectorEngineConfig {
            dimension,
            ..Default::default()
        };

        let vector_engine = crate::vector_engine::RegulogVectorEngine::new(config)?;

        // Load index from buffer (this would need USearch buffer loading support)
        // For now, we'll skip the actual loading
        warn!("Vector engine loading from buffer not fully implemented");

        self.vector_engine = Some(vector_engine);

        let load_time = load_start.elapsed();
        info!("Vector engine loaded in {:?}", load_time);

        Ok(())
    }

    /// Fast rule loading by ID
    pub fn load_rule_by_id(&self, rule_id: &str) -> Result<Option<SRFCompiledRule>> {
        let rule_id_hash = self.hash_rule_id(rule_id);

        // Binary search in index
        if let Some(index_entry) = self.rule_index.iter().find(|e| e.rule_id_hash == rule_id_hash) {
            return self.load_rule_by_offset(index_entry.rule_offset, index_entry.rule_size);
        }

        Ok(None)
    }

    fn load_rule_by_offset(&self, offset: u64, size: u32) -> Result<Option<SRFCompiledRule>> {
        let rule_start = offset as usize;
        if rule_start + 4 + size as usize > self.mmap.len() {
            return Err(SrfError::InvalidRuleData { offset }.into());
        }

        // Skip size prefix (4 bytes) and read rule data
        let rule_data = &self.mmap[rule_start + 4..rule_start + 4 + size as usize];
        let rule: SRFCompiledRule = bincode::deserialize(rule_data)?;

        Ok(Some(rule))
    }

    /// Batch load rules by filter criteria
    pub fn load_rules_by_filter(&self, domain: Option<&str>, rule_type: Option<&str>) -> Result<Vec<SRFCompiledRule>> {
        let domain_code = domain.map(|d| self.encode_domain(d));
        let type_code = rule_type.map(|t| self.encode_rule_type(t));

        let mut rules = Vec::new();

        for index_entry in &self.rule_index {
            // Filter by domain and type
            if let Some(dc) = domain_code {
                if index_entry.domain != dc { continue; }
            }
            if let Some(tc) = type_code {
                if index_entry.rule_type != tc { continue; }
            }

            // Load rule
            if let Some(rule) = self.load_rule_by_offset(index_entry.rule_offset, index_entry.rule_size)? {
                rules.push(rule);
            }
        }

        Ok(rules)
    }

    /// Similarity search using loaded vector engine
    pub fn similarity_search(&self, query_embedding: &[f32], k: usize) -> Result<crate::vector_engine::VectorSearchResult> {
        if let Some(ref vector_engine) = self.vector_engine {
            return vector_engine.similarity_search(query_embedding, k);
        }

        Err(crate::errors::VectorError::IndexNotInitialized.into())
    }

    /// Get rule provenance information
    pub fn get_rule_provenance(&self, rule_id: &str) -> Option<&crate::multi_document::RuleProvenance> {
        self.rule_provenance.as_ref()?.get(rule_id)
    }

    /// Get all source documents
    pub fn get_source_documents(&self) -> Option<&Vec<crate::multi_document::SourceDocument>> {
        self.source_documents.as_ref()
    }

    /// Get source document by ID
    pub fn get_source_document(&self, document_id: &str) -> Option<&crate::multi_document::SourceDocument> {
        self.source_documents.as_ref()?
            .iter()
            .find(|doc| doc.document_id == document_id)
    }

    /// Check if this SRF file contains multi-document data
    pub fn has_multi_document_data(&self) -> bool {
        self.header.source_document_count > 0
    }

    /// Get reader statistics
    pub fn stats(&self) -> SRFStats {
        SRFStats {
            rule_count: self.header.rule_count,
            file_size_bytes: self.mmap.len(),
            vector_engine_loaded: self.vector_engine.is_some(),
            version: self.header.version,
            source_document_count: self.header.source_document_count,
            has_multi_document_data: self.has_multi_document_data(),
        }
    }

    // Helper methods
    fn hash_rule_id(&self, rule_id: &str) -> u64 {
        use std::collections::hash_map::DefaultHasher;
        use std::hash::{Hash, Hasher};

        let mut hasher = DefaultHasher::new();
        rule_id.hash(&mut hasher);
        hasher.finish()
    }

    fn encode_rule_type(&self, rule_type: &str) -> u8 {
        match rule_type {
            "obligation" => 1,
            "prohibition" => 2,
            "permission" => 3,
            "definition" => 4,
            "conditional" => 5,
            "threshold" => 6,
            "procedural" => 7,
            "reporting" => 8,
            "principle" => 9,
            _ => 0,
        }
    }

    fn encode_domain(&self, domain: &str) -> u8 {
        match domain {
            "financial_services" => 1,
            "data_privacy" => 2,
            "ai_governance" => 3,
            "healthcare" => 4,
            "environmental" => 5,
            _ => 0,
        }
    }
}

/// SRF file statistics
#[derive(Debug, Serialize, Deserialize)]
pub struct SRFStats {
    pub rule_count: u64,
    pub file_size_bytes: usize,
    pub vector_engine_loaded: bool,
    pub version: u32,
    pub source_document_count: u32,
    pub has_multi_document_data: bool,
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::NamedTempFile;

    fn create_test_rule(id: &str, embedding_dim: usize) -> SRFCompiledRule {
        SRFCompiledRule {
            rule_id: id.to_string(),
            rule_text: format!("Test rule {}", id),
            datalog_code: format!("test_rule({}).", id),
            squirrel_code: format!("function test_{}() {{}}", id),
            entities: vec!["entity1".to_string(), "entity2".to_string()],
            relationships: vec!["relationship1".to_string()],
            thresholds: vec!["threshold1".to_string()],
            cross_references: vec!["ref1".to_string()],
            embedding: (0..embedding_dim).map(|i| i as f32 / 100.0).collect(),
            metadata: RuleMetadata {
                rule_id: id.to_string(),
                rule_type: "obligation".to_string(),
                domain: "financial_services".to_string(),
                token_count: 100,
                confidence: 0.9,
                file_offset: 0,
                jurisdiction_type: "rule_based".to_string(),
                confidence_threshold: 0.6,
            },
            exemplar_clusters: vec![],
            confidence_threshold: 0.6,
        }
    }

    fn create_test_principle(id: &str, embedding_dim: usize) -> SRFCompiledRule {
        SRFCompiledRule {
            rule_id: id.to_string(),
            rule_text: format!("Test principle {}", id),
            datalog_code: format!("test_principle({}).", id),
            squirrel_code: format!("function test_{}() {{}}", id),
            entities: vec!["entity1".to_string()],
            relationships: vec!["relationship1".to_string()],
            thresholds: vec!["threshold1".to_string()],
            cross_references: vec!["ref1".to_string()],
            embedding: (0..embedding_dim).map(|i| i as f32 / 100.0).collect(),
            metadata: RuleMetadata {
                rule_id: id.to_string(),
                rule_type: "principle".to_string(),
                domain: "financial_services".to_string(),
                token_count: 100,
                confidence: 0.9,
                file_offset: 0,
                jurisdiction_type: "principle_based".to_string(),
                confidence_threshold: 0.65,
            },
            exemplar_clusters: vec![
                ExemplarCluster {
                    cluster_id: "c1".to_string(),
                    name: "Test cluster".to_string(),
                    positive_exemplars: vec!["Good example".to_string()],
                    negative_exemplars: vec!["Bad example".to_string()],
                    weight: 1.0,
                },
            ],
            confidence_threshold: 0.65,
        }
    }

    #[test]
    fn test_srf_write_read_cycle() {
        let temp_file = NamedTempFile::new().unwrap();
        let file_path = temp_file.path();

        // Create test rules
        let rules = vec![
            create_test_rule("rule1", 384),
            create_test_rule("rule2", 384),
            create_test_rule("rule3", 384),
        ];

        // Write SRF file
        {
            let mut writer = SRFWriter::new(file_path).unwrap();
            writer.write_compiled_rules(&rules).unwrap();
        }

        // Read SRF file
        let reader = SRFReader::new(file_path).unwrap();

        // Verify stats
        let stats = reader.stats();
        assert_eq!(stats.rule_count, 3);
        assert_eq!(stats.version, SRF_VERSION);

        // Test rule loading by ID
        let loaded_rule = reader.load_rule_by_id("rule1").unwrap();
        assert!(loaded_rule.is_some());

        let rule = loaded_rule.unwrap();
        assert_eq!(rule.rule_id, "rule1");
        assert_eq!(rule.rule_text, "Test rule rule1");
        assert_eq!(rule.embedding.len(), 384);

        // Test rule loading by filter
        let financial_rules = reader.load_rules_by_filter(Some("financial_services"), None).unwrap();
        assert_eq!(financial_rules.len(), 3);

        let obligation_rules = reader.load_rules_by_filter(None, Some("obligation")).unwrap();
        assert_eq!(obligation_rules.len(), 3);
    }

    #[test]
    fn test_srf_principle_round_trip() {
        let temp_file = NamedTempFile::new().unwrap();
        let file_path = temp_file.path();

        let rules = vec![
            create_test_rule("rule1", 384),
            create_test_principle("principle1", 384),
        ];

        {
            let mut writer = SRFWriter::new(file_path).unwrap();
            writer.write_compiled_rules(&rules).unwrap();
        }

        let reader = SRFReader::new(file_path).unwrap();
        let stats = reader.stats();
        assert_eq!(stats.rule_count, 2);

        // Filter by principle type
        let principle_rules = reader.load_rules_by_filter(None, Some("principle")).unwrap();
        assert_eq!(principle_rules.len(), 1);
        assert_eq!(principle_rules[0].rule_id, "principle1");
        assert_eq!(principle_rules[0].metadata.rule_type, "principle");
        assert_eq!(principle_rules[0].metadata.jurisdiction_type, "principle_based");
        assert_eq!(principle_rules[0].exemplar_clusters.len(), 1);
        assert_eq!(principle_rules[0].exemplar_clusters[0].cluster_id, "c1");
    }

    #[test]
    fn test_srf_header_fits_slot() {
        // Largest possible values: bincode 1 uses fixed-width integers, so this is
        // also the size of every header.
        let header = SRFHeader::new_multi_document(
            u64::MAX,
            u32::MAX,
            u64::MAX,
            u64::MAX,
            u64::MAX,
            u64::MAX,
            u64::MAX,
            u64::MAX,
        );
        let size = bincode::serialized_size(&header).unwrap() as usize;
        assert!(
            size <= SRF_HEADER_SIZE,
            "header is {size} bytes, slot is {SRF_HEADER_SIZE}"
        );
    }

    #[test]
    fn test_srf_file_layout_starts_rules_after_header_slot() {
        let temp_file = NamedTempFile::new().unwrap();
        let file_path = temp_file.path();
        let rules = vec![create_test_rule("rule1", 8)];

        {
            let mut writer = SRFWriter::new(file_path).unwrap();
            writer.write_compiled_rules(&rules).unwrap();
        }

        let bytes = std::fs::read(file_path).unwrap();
        let header_len = bincode::serialized_size(&SRFHeader::new(0, 0, 0, 0)).unwrap() as usize;
        // Header first, then zero padding up to the slot boundary.
        assert_eq!(&bytes[..8], SRF_MAGIC);
        assert!(bytes[header_len..SRF_HEADER_SIZE].iter().all(|&b| b == 0));
        // The first rule's length prefix and data sit intact right after the slot.
        let rule_data = bincode::serialize(&rules[0]).unwrap();
        let prefix = (rule_data.len() as u32).to_le_bytes();
        assert_eq!(&bytes[SRF_HEADER_SIZE..SRF_HEADER_SIZE + 4], &prefix);
        assert_eq!(
            &bytes[SRF_HEADER_SIZE + 4..SRF_HEADER_SIZE + 4 + rule_data.len()],
            &rule_data[..]
        );
    }

    #[test]
    fn test_srf_multi_document_round_trip() {
        use crate::multi_document::{
            DerivationMethod, DocumentType, RuleProvenance, SourceDocument,
        };
        use chrono::Utc;

        let temp_file = NamedTempFile::new().unwrap();
        let file_path = temp_file.path();

        let rules = vec![create_test_rule("rule1", 16), create_test_rule("rule2", 16)];
        let source_documents = vec![SourceDocument {
            document_id: "fca-cobs".to_string(),
            document_title: "FCA COBS".to_string(),
            document_type: DocumentType::PrimaryRegulation,
            authority: "FCA".to_string(),
            jurisdiction: "UK".to_string(),
            version: "1".to_string(),
            effective_date: None,
            file_path: "cobs.pdf".to_string(),
            document_hash: "abc123".to_string(),
            processing_timestamp: Utc::now(),
            language: "en".to_string(),
            document_hierarchy: None,
        }];
        let mut rule_provenance = HashMap::new();
        rule_provenance.insert(
            "rule1".to_string(),
            RuleProvenance {
                rule_id: "rule1".to_string(),
                source_documents: vec![],
                primary_source: "fca-cobs".to_string(),
                derivation_method: DerivationMethod::DirectExtraction,
                confidence_sources: HashMap::new(),
                conflict_resolutions: vec![],
                last_updated: Utc::now(),
                update_reason: None,
            },
        );

        {
            let mut writer = SRFWriter::new(file_path).unwrap();
            writer
                .write_compiled_rules_with_sources(&rules, &source_documents, &rule_provenance)
                .unwrap();
        }

        let reader = SRFReader::new(file_path).unwrap();
        let stats = reader.stats();
        assert_eq!(stats.rule_count, 2);
        assert_eq!(stats.source_document_count, 1);
        assert!(stats.has_multi_document_data);

        let doc = reader.get_source_document("fca-cobs").unwrap();
        assert_eq!(doc.document_title, "FCA COBS");
        assert_eq!(
            reader.get_rule_provenance("rule1").unwrap().primary_source,
            "fca-cobs"
        );

        for id in ["rule1", "rule2"] {
            let rule = reader.load_rule_by_id(id).unwrap().unwrap();
            assert_eq!(rule.rule_id, id);
            assert_eq!(rule.embedding, rules[0].embedding);
        }
    }

    #[test]
    fn test_srf_reader_rejects_version_1_file() {
        // Version 1 put rule data at byte 64; its files cannot be trusted.
        let mut header = SRFHeader::new(1, 0, 0, 0);
        header.version = 1;
        let mut bytes = bincode::serialize(&header).unwrap();
        bytes.resize(SRF_HEADER_SIZE + 16, 0);

        let header = SRFReader::read_header(&bytes).unwrap();
        let err = header.validate().unwrap_err();
        assert!(
            matches!(
                err,
                crate::errors::RegulogError::SrfFormat(SrfError::UnsupportedVersion { version: 1 })
            ),
            "{err:?}"
        );
    }

    #[test]
    fn test_srf_reader_rejects_file_shorter_than_header_slot() {
        let bytes = vec![0u8; SRF_HEADER_SIZE - 1];
        assert!(SRFReader::read_header(&bytes).is_err());
    }

    #[test]
    fn test_srf_header_validation() {
        let valid_header = SRFHeader::new(100, 1000, 2000, 3000);
        assert!(valid_header.validate().is_ok());

        let mut invalid_magic = valid_header.clone();
        invalid_magic.magic = *b"INVALID\0";
        assert!(invalid_magic.validate().is_err());

        let mut invalid_version = valid_header.clone();
        invalid_version.version = 999;
        assert!(invalid_version.validate().is_err());
    }
}