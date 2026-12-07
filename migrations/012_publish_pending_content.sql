UPDATE courses
   SET publication_status = CASE
         WHEN EXISTS (SELECT 1 FROM lessons l WHERE l.course_id = courses.id) THEN 'approved'
         ELSE 'draft'
       END,
       is_published = CASE
         WHEN EXISTS (SELECT 1 FROM lessons l WHERE l.course_id = courses.id) THEN 1
         ELSE 0
       END,
       rejection_reason = NULL
 WHERE publication_status = 'pending';

UPDATE products
   SET publication_status = CASE
         WHEN product_type = 'course' AND course_id IS NOT NULL
              AND EXISTS (SELECT 1 FROM courses c WHERE c.id = products.course_id
                          AND c.is_published = 1 AND c.publication_status = 'approved')
           THEN 'approved'
         WHEN product_type = 'course' AND course_id IS NOT NULL THEN 'draft'
         ELSE 'approved'
       END,
       is_active = CASE
         WHEN product_type = 'course' AND course_id IS NOT NULL
              AND EXISTS (SELECT 1 FROM courses c WHERE c.id = products.course_id
                          AND c.is_published = 1 AND c.publication_status = 'approved')
           THEN CASE WHEN price > 0 THEN 1 ELSE 0 END
         WHEN product_type = 'course' AND course_id IS NOT NULL THEN 0
         ELSE 1
       END,
       rejection_reason = NULL
 WHERE publication_status = 'pending';

UPDATE products
   SET publication_status = 'draft', is_active = 0
 WHERE product_type = 'course'
   AND course_id IS NOT NULL
   AND EXISTS (
         SELECT 1 FROM courses c
         WHERE c.id = products.course_id
           AND c.creator_id IS NOT products.creator_id
       )
   AND NOT EXISTS (
         SELECT 1 FROM users u
         WHERE u.id = products.creator_id AND u.role = 'admin'
       );

UPDATE products
   SET is_active = CASE
         WHEN price > 0 AND EXISTS (
           SELECT 1 FROM courses c
           WHERE c.id = products.course_id
             AND c.is_published = 1
             AND c.publication_status = 'approved'
         ) THEN 1
         ELSE 0
       END
 WHERE product_type = 'course'
   AND course_id IS NOT NULL
   AND publication_status = 'approved';

UPDATE tutorials
   SET publication_status = CASE
         WHEN EXISTS (SELECT 1 FROM tutorial_steps s WHERE s.tutorial_id = tutorials.id)
           THEN 'approved'
         ELSE 'draft'
       END,
       rejection_reason = NULL
 WHERE publication_status = 'pending';

UPDATE articles
   SET publication_status = 'approved',
       rejection_reason = NULL
 WHERE publication_status = 'pending';

UPDATE content_documents
   SET publication_status = 'approved',
       status = 'published',
       slug = COALESCE(slug, 'konten-' || id),
       published_at = COALESCE(published_at, updated_at, created_at, CURRENT_TIMESTAMP),
       rejection_reason = NULL
 WHERE publication_status = 'pending';
